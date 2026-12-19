"""Profile safety, server search, VPN Gate parsing, recovery and preferences."""
import base64
import json
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from aurora import free_proxy, vpngate
from aurora.core import (Canceled, Intercepted, choose_model, embed_credentials, fastest, guess_country,
    needs_credentials, validate_profile)
from aurora.free_proxy import FreeProxy, KnownServers, WindowsProxy, parse_candidate
from aurora.services import Store, Tunnel, latency, picker
from aurora.settings import Settings

WG='[Interface]\nPrivateKey = SECRET\nAddress = 10.0.0.2/32\n[Peer]\nPublicKey = PUBLIC\nEndpoint = example.org:51820\n'
OVPN='client\ndev tun\nproto tcp\nremote 8.8.4.4 443\n<ca>\ncert\n</ca>\n'

class Registry:
    """In-memory stand-in: these tests never touch the real Windows proxy."""
    def __init__(self):
        self.values={'ProxyEnable':[0,4],'ProxyServer':None,'ProxyOverride':None,'AutoConfigURL':None,'ConnectionOptions':[[9,None,None,None],0]}
    def snapshot(self): return {k:self.values.get(k) for k in WindowsProxy.KEYS}
    def write(self,values): self.values.update(json.loads(json.dumps(values)))

class ProfileTests(unittest.TestCase):
    def test_parse_errors_never_echo_private_keys(self):
        for text in ('PrivateKey = SECRET\n'+WG,WG+'SECRETLINE\n',WG.replace('PrivateKey =','PrivateKey SECRET')):
            with self.assertRaises(ValueError) as caught: validate_profile(text,'.conf')
            self.assertNotIn('SECRET',str(caught.exception).upper())
    def test_host_cannot_become_a_ping_option(self):
        with self.assertRaises(ValueError): validate_profile(WG.replace('example.org','-t'),'.conf')
        with self.assertRaises(ValueError): validate_profile(OVPN.replace('8.8.4.4','-t'),'.ovpn')
    def test_wireguard_comments_and_multiple_peers(self):
        text=WG.replace(':51820',':51820 # home')+'[Peer]\nPublicKey = B\nEndpoint = other.org:1\n'
        self.assertEqual(validate_profile(text,'.conf'),('wireguard','example.org'))
        self.assertEqual(validate_profile(WG.replace('example.org','[2001:db8::1]'),'.conf')[1],'2001:db8::1')
    def test_setenv_cannot_smuggle_directives(self):
        validate_profile(OVPN+'setenv opt block-outside-dns\nsetenv CLIENT_CERT 0\n','.ovpn')
        for line in ('setenv opt up evil.exe','setenv PATH evil','script-security 2','plugin evil.dll','auth-user-pass C:/file'):
            with self.assertRaises(ValueError): validate_profile(OVPN+line+'\n','.ovpn')
    def test_credentials_are_embedded_only_when_needed(self):
        text=OVPN+'auth-user-pass\n'
        self.assertTrue(needs_credentials(text)); self.assertFalse(needs_credentials(OVPN))
        with self.assertRaisesRegex(ValueError,'username'): validate_profile(text,'.ovpn')
        done=embed_credentials(text,'me','pw'); self.assertFalse(needs_credentials(done)); validate_profile(done,'.ovpn')
        for bad in (('',''),('me','pw\nup evil.exe'),('me','</auth-user-pass>')):
            with self.assertRaises(ValueError): embed_credentials(text,*bad)
    def test_country_guess(self):
        for name,code in (('us-ny-01','US'),('uk_london','GB'),('My Netherlands node','NL'),('vpn-DE-12','DE'),('south-korea 2','KR'),('my vpn in home','XX'),('node','XX')):
            self.assertEqual(guess_country(name),code,name)
    def test_embedding_and_vision_models_are_not_preferred(self):
        models=[{'name':'nomic-embed-text','size':2e9},{'name':'bge','size':2e9,'capabilities':['embedding']},
                {'name':'moondream','size':2e9,'capabilities':['completion','vision'],'modified_at':'2030'},{'name':'llama3.2:1b','size':1e9,'capabilities':['completion']}]
        self.assertEqual(choose_model(models),'llama3.2:1b')
        with self.assertRaises(ValueError): choose_model(models[:2])

class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup); self.root=Path(self.tmp.name)
        self.store=Store(self.root/'data')
    def write(self,name,text): (self.root/name).write_text(text); return self.root/name
    def test_edit_and_remove(self):
        p=self.store.add(self.write('a.conf',WG),'NL','A'); self.store.update(p['id'],name='B',restricted=True)
        self.assertEqual(self.store.profiles()[0]['name'],'B'); path=self.store.path(p); self.assertTrue(path.exists())
        self.store.remove(p['id']); self.assertEqual(self.store.profiles(),[]); self.assertFalse(path.exists())
        with self.assertRaises(ValueError): self.store.update(p['id'],host='-t')
    def test_damaged_index_does_not_leave_orphaned_keys(self):
        source=self.write('a.conf',WG); self.store.index.write_text('{broken')
        with self.assertRaisesRegex(ValueError,'damaged'): self.store.add(source,'NL','A')
        self.assertEqual(list(self.store.root.glob('*.conf')),[])
    def test_signin_profile_is_stored_ready_to_use(self):
        p=self.store.add(self.write('a.ovpn',OVPN+'auth-user-pass\n'),'US','A',username='me',password='pw')
        validate_profile(self.store.path(p).read_text(),'.ovpn'); self.assertNotIn('pw',self.store.index.read_text())

class RouteTests(unittest.TestCase):
    servers=[{'id':'slow','latency_ms':900},{'id':'unknown','latency_ms':None},{'id':'fast','latency_ms':90}]
    def test_fastest_ignores_unknown_latency(self): self.assertEqual(fastest(self.servers)['id'],'fast')
    def test_ai_failure_falls_back_once_and_is_not_asked_again(self):
        ai=Mock(); ai.choose.side_effect=ValueError('bad'); pick=picker(ai,'model')
        self.assertEqual(pick(self.servers)['id'],'fast'); self.assertEqual(pick(self.servers)['id'],'fast')
        ai.choose.assert_called_once(); self.assertFalse(pick.state['by_ai'])
    def test_ai_choice_is_used_when_available(self):
        ai=Mock(); ai.choose.return_value=self.servers[0]; pick=picker(ai,'model')
        self.assertEqual(pick(self.servers)['id'],'slow'); self.assertTrue(pick.state['by_ai'])
    def test_unreachable_ping_is_unknown(self):
        reply=Mock(stdout='Reply from 192.168.1.5: Destination host unreachable.\n')
        with patch('aurora.services.run',return_value=reply): self.assertIsNone(latency('example.org'))
        reply.stdout='Reply from 8.8.8.8: bytes=32 time=14ms TTL=117\n'
        with patch('aurora.services.os.name','nt'),patch('aurora.services.system_tool',return_value='ping'),patch('aurora.services.run',return_value=reply):
            self.assertEqual(latency('example.org'),14)

class OfflineTests(unittest.TestCase):
    def test_dns_failure_is_not_reported_as_no_internet(self):
        import requests
        with patch.object(free_proxy,'exit_ip',side_effect=requests.ConnectionError()),patch.object(free_proxy.socket,'create_connection') as reach:
            with self.assertRaisesRegex(ValueError,'DNS'): free_proxy.own_ip()
            reach.side_effect=OSError()
            with self.assertRaisesRegex(ValueError,'No internet'): free_proxy.own_ip()

class SearchTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.registry=Registry(); self.before=self.registry.snapshot(); self.free=FreeProxy(Path(tmp.name))
        self.free.settings=WindowsProxy(Path(tmp.name),registry=self.registry,probe=lambda:'9.9.9.9')
        self.pool=[parse_candidate(f'http://8.8.8.{n}:80','US') for n in range(1,100)]
        for target,value in (('own_ip',lambda:'1.1.1.1'),('discover',lambda country:list(self.pool))):
            p=patch.object(free_proxy,target,value); p.start(); self.addCleanup(p.stop)
    def connect(self,probe,**options):
        self.free.begin()
        with patch.object(free_proxy,'probe_candidate',probe): return self.free.connect('US',fastest,lambda value,message:None,**options)
    def only(self,*numbers):
        urls={f'http://8.8.8.{n}:80' for n in numbers}
        return lambda p,direct,country:dict(p,ip='9.9.9.9',latency_ms=5) if p['url'] in urls else None
    def test_connects_remembers_and_restores(self):
        server,ip=self.connect(self.only(50)); self.assertEqual((server['url'],ip),('http://8.8.8.50:80','9.9.9.9'))
        self.assertEqual([p['url'] for p in self.free.known.load('US')],['http://8.8.8.50:80']); self.assertEqual(self.free.known.load('DE'),[])
        self.free.disconnect(); self.assertEqual(self.registry.snapshot(),self.before)
    def test_excluded_server_is_not_reused(self):
        bad=self.pool[49]['id']; server,_=self.connect(self.only(50,60),exclude={bad}); self.assertNotEqual(server['id'],bad)
        self.free.disconnect()
        with self.assertRaisesRegex(ValueError,'both working and safe'): self.connect(self.only(50),exclude={bad})
    def test_does_not_wait_for_slow_probes_after_success(self):
        release=threading.Event(); self.addCleanup(release.set); good=self.only(1,2,3,4)
        def probe(p,direct,country): return good(p,direct,country) or (release.wait(20) and None)
        start=time.monotonic(); self.connect(probe); self.assertLess(time.monotonic()-start,3); self.free.disconnect()
    def test_remembered_server_connects_without_waiting_for_lists(self):
        self.connect(self.only(50)); self.free.disconnect(); release=threading.Event(); self.addCleanup(release.set); start=time.monotonic()
        with patch.object(free_proxy,'discover',lambda country:release.wait(20) and []): self.connect(self.only(50))
        self.assertLess(time.monotonic()-start,2); self.free.disconnect()
    def test_empty_lists_have_a_clear_message(self):
        self.pool.clear()
        with self.assertRaisesRegex(ValueError,'No public servers'): self.connect(self.only())
    def test_search_gives_up_after_the_time_limit(self):
        release=threading.Event(); self.addCleanup(release.set)
        with patch.object(free_proxy,'SEARCH_SECONDS',.3),self.assertRaisesRegex(ValueError,'both working and safe'): self.connect(lambda *a:release.wait(20) and None)
    def test_likely_servers_are_tested_first(self):
        rows=[{'proxy':f'http://8.8.8.{n}:80','protocol':'http','https':n>90} for n in range(1,100)]
        reply=Mock(); reply.iter_content.return_value=[__import__('json').dumps(rows).encode()]; reply.__enter__=lambda s:s; reply.__exit__=lambda *a:None
        with patch('requests.Session.get',return_value=reply): found=free_proxy.fetch_source(('US','list','https://x'))
        self.assertEqual(sum(p['likely'] for p in found),9)
    def test_cancel_is_quick_and_changes_nothing(self):
        release=threading.Event(); self.addCleanup(release.set)
        threading.Timer(.2,lambda:self.free.cancel.set()).start(); start=time.monotonic()
        with self.assertRaises(Canceled): self.connect(lambda *a:release.wait(20) and None)
        self.assertLess(time.monotonic()-start,2); self.assertEqual(self.registry.snapshot(),self.before)
    def test_cancel_before_start_is_not_lost(self):
        self.free.begin(); self.free.cancel.set()
        with self.assertRaises(Canceled): self.free.connect('US',fastest,lambda value,message:None)
    def test_wrong_country_exit_is_rejected(self):
        p=self.pool[0]
        with patch.object(free_proxy,'exit_ip',return_value='9.9.9.9'),patch.object(free_proxy,'exit_country',return_value='DE'),patch.object(free_proxy,'check_tls',return_value=204):
            self.assertIsNone(free_proxy.probe_candidate(p,'1.1.1.1','US'))
            self.assertEqual(free_proxy.probe_candidate(p,'1.1.1.1')['country'],'DE')
    def test_damaged_server_cache_is_ignored(self):
        self.free.known.path.write_text('[{"url":"http://127.0.0.1:1","country":"US"},5]'); self.assertEqual(self.free.known.load(),[])

class InterceptionTests(unittest.TestCase):
    server=parse_candidate('http://8.8.8.8:80','US')
    def forged(self):
        import requests
        return requests.exceptions.SSLError('[SSL: CERTIFICATE_VERIFY_FAILED] self-signed certificate in certificate chain')
    def get(self,bad):
        """Genuine replies except for the given host, as the live interceptor behaved."""
        def get(client,url,**options):
            if bad in url: raise self.forged()
            reply=Mock(status_code=204,text='loc=US\n',content=b'9.9.9.9'); reply.__enter__=lambda s:s; reply.__exit__=lambda *a:None; return reply
        return patch('requests.Session.get',get)
    def test_server_forging_any_checked_site_is_rejected(self):
        with self.get('nothing.invalid'): self.assertEqual(free_proxy.probe_candidate(self.server,'1.1.1.1','US')['ip'],'9.9.9.9')
        for site in ('google.com','cloudflare.com'):
            with self.get(site): self.assertIsNone(free_proxy.probe_candidate(self.server,'1.1.1.1','US'),site)
        with self.get('github.com'),patch.object(free_proxy,'TLS_URLS',('https://github.com/',)): self.assertIsNone(free_proxy.probe_candidate(self.server,'1.1.1.1','US'))
    def test_google_must_answer_normally(self):
        with self.get('nothing.invalid'),patch.object(free_proxy,'check_tls',return_value=200): self.assertIsNone(free_proxy.probe_candidate(self.server,'1.1.1.1','US'))
    def connected(self,folder):
        free=FreeProxy(Path(folder)); free.active=dict(self.server); free.direct_ip='1.1.1.1'; free.settings=Mock(); free.known.remember(self.server); return free
    def test_interception_while_connected_disconnects_and_forgets_the_server(self):
        with tempfile.TemporaryDirectory() as tmp:
            free=self.connected(tmp)
            with patch.object(free_proxy,'windows_exit_ip',return_value='9.9.9.9'),self.get('https://'):
                with self.assertRaises(Intercepted): free.healthy_ip()
            self.assertEqual(free.known.load(),[])
    def test_one_slow_site_does_not_disconnect(self):
        import requests
        with tempfile.TemporaryDirectory() as tmp:
            free=self.connected(tmp)
            with patch.object(free_proxy,'windows_exit_ip',return_value='9.9.9.9'),patch('requests.Session.get',side_effect=requests.ConnectTimeout()): self.assertEqual(free.healthy_ip(),'9.9.9.9')
            self.assertEqual(len(free.known.load()),1)

class RestoreTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup); self.root=Path(tmp.name)
        self.registry=Registry(); self.before=self.registry.snapshot(); self.guard=Mock()
        self.proxy=WindowsProxy(self.root,registry=self.registry,probe=lambda:'9.9.9.9',guard=self.guard)
    def test_changing_another_option_does_not_strand_the_public_proxy(self):
        self.proxy.apply('http://8.8.8.8:80','1.1.1.1')
        self.registry.values['AutoConfigURL']=['http://corp/pac',1]
        self.registry.values['ConnectionOptions'][0][0]=7; self.registry.values['ConnectionOptions'][0][3]='http://corp/pac'
        self.proxy.restore(); after=self.registry.snapshot()
        self.assertNotIn('8.8.8.8',json.dumps(after)); self.assertEqual(after['AutoConfigURL'],['http://corp/pac',1])
        self.assertEqual(after['ConnectionOptions'][0][0]&2,0); self.assertEqual(after['ConnectionOptions'][0][3],'http://corp/pac')
    def test_home_network_bypasses_the_public_proxy(self):
        self.proxy.apply('http://8.8.8.8:80','1.1.1.1'); bypass=self.registry.values['ProxyOverride'][0].split(';')
        for rule in ('192.168.*','10.*','172.16.*','172.31.*','<local>'): self.assertIn(rule,bypass)
        self.assertNotIn('172.32.*',bypass)
    def test_restart_guard_is_armed_only_while_connected(self):
        self.proxy.apply('http://8.8.8.8:80','1.1.1.1'); self.guard.assert_called_once_with(True)
        self.proxy.restore(); self.guard.assert_called_with(False)
    def test_damaged_journal_is_reported_once(self):
        self.proxy.journal.write_text('{broken')
        with self.assertRaisesRegex(ValueError,'Repair internet'): self.proxy.recover()
        self.proxy.recover()
    def test_turn_off_clears_a_leftover_proxy(self):
        self.proxy.apply('http://8.8.8.8:80','1.1.1.1'); self.assertIn('8.8.8.8',self.proxy.current_proxy())
        self.proxy.turn_off(); self.assertIsNone(self.proxy.current_proxy())

class GateTests(unittest.TestCase):
    def row(self,config,country='JP',score='5'): return ','.join(['h','1.2.3.4',score,'1','1','Japan',country,'1','1','1','1','log','op','',base64.b64encode(config.encode()).decode()])
    def test_parses_sorts_and_rejects_unsafe_configs(self):
        text='\r\n'.join(['*vpn_servers','#HostName,IP',self.row(OVPN),self.row(OVPN,'KR','9'),self.row(OVPN+'up evil.exe\n'),'broken','*'])
        found=vpngate.parse(text); self.assertEqual([p['country'] for p in found],['KR','JP'])
        self.assertEqual((found[0]['host'],found[0]['tcp_port'],found[0]['temporary']),('8.8.4.4',443,True))
        self.assertIsNone(vpngate.parse(self.row(OVPN.replace('tcp','udp')))[0]['tcp_port'])

class TunnelTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup); root=Path(tmp.name)
        self.store=Mock(root=root); self.store.path=lambda p:root/(p['id']+'.ovpn'); self.tunnel=Tunnel(self.store)
    def server(self,n): return dict(id=f'{n:032x}',protocol='openvpn',host='h',country='JP',name=f's{n}',config=OVPN,temporary=True)
    def test_next_server_is_tried_after_a_failure(self):
        tried=[]
        def connect(p,timeout):
            tried.append(p['name'])
            if len(tried)<3: raise ValueError('down')
            return p
        self.tunnel.begin()
        with patch.object(self.tunnel,'connect',connect):
            self.assertEqual(self.tunnel.connect_any([self.server(n) for n in (1,2,3,4)],lambda c:c[0],lambda *a:None)['name'],'s3')
    def test_cancel_stops_a_handshake_and_cleans_up(self):
        process=Mock(pid=4); process.poll.return_value=None; self.tunnel.begin(); threading.Timer(.2,self.tunnel.cancel.set).start()
        with patch.object(self.tunnel,'requirements'),patch('aurora.services.executable',return_value='openvpn'),patch('aurora.services.subprocess.Popen',return_value=process):
            with self.assertRaises(Canceled): self.tunnel.connect_any([self.server(1),self.server(2)],lambda c:c[0],lambda *a:None)
        process.terminate.assert_called_once(); self.assertIsNone(self.tunnel.active); self.assertEqual(list(self.store.root.iterdir()),[])
    def test_crash_recovery_never_kills_an_unrelated_process(self):
        self.tunnel.active=self.server(1); self.tunnel.process=Mock(pid=77); self.tunnel.write_journal()
        fresh=Tunnel(self.store)
        with patch('aurora.services.run',return_value=Mock(stdout='"notepad.exe","77"')) as run:
            fresh.recover(); self.assertEqual(run.call_count,1)
        self.assertFalse(fresh.journal.exists())
    def test_failed_wireguard_install_can_still_be_disconnected(self):
        self.tunnel.active={'id':'0'*32,'protocol':'wireguard'}
        def run(args,timeout=20): raise subprocess.CalledProcessError(1060 if 'query' in args else 1,args)
        with patch('aurora.services.run',run),patch('aurora.services.executable',return_value='wireguard'): self.tunnel.disconnect()
        self.assertIsNone(self.tunnel.active)

class SettingsTests(unittest.TestCase):
    def test_roundtrip_and_damaged_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            Settings(tmp).set(country='JP',auto_connect=True); self.assertEqual(Settings(tmp)['country'],'JP'); self.assertTrue(Settings(tmp)['auto_connect'])
            path=Path(tmp)/'settings.json'; path.write_text('{"mode":"evil","use_ai":"yes","country":5}')
            saved=Settings(tmp); self.assertEqual((saved['mode'],saved['use_ai'],saved['country']),('proxy',True,None))
            path.write_text('[broken'); self.assertEqual(Settings(tmp)['mode'],'proxy')
            with self.assertRaises(KeyError): saved.set(unknown=1)

if __name__=='__main__': unittest.main()

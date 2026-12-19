"""AIHub-style public proxy discovery, with reversible Windows proxy settings.

This mode is NOT an encrypted full-device VPN. Only applications honoring the
Windows user proxy settings use it. All IP probes use certificate-verified HTTPS.
"""
import ctypes
from ctypes import wintypes
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import random
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from urllib.parse import urlsplit

import requests
from .core import Canceled, Intercepted, NoServers, SettingsChanged
from .settings import recovery_guard

IP_URL='https://api.ipify.org?format=json'
HEALTH_URLS=(IP_URL,'https://checkip.amazonaws.com/')
COUNTRY_URL='https://www.cloudflare.com/cdn-cgi/trace'
# Some servers leave IP-lookup sites alone but forge certificates for everything else,
# so a server must also pass a genuine TLS connection to ordinary sites.
GOOGLE_URL='https://www.google.com/generate_204'
TLS_URLS=('https://www.wikipedia.org/','https://github.com/','https://www.microsoft.com/','https://www.mozilla.org/','https://www.python.org/')
# Local networks stay direct: a public proxy cannot reach them and must not see them.
BYPASS=';'.join(['<local>','localhost','127.*','[::1]','10.*','192.168.*','169.254.*']+[f'172.{n}.*' for n in range(16,32)])
WORKERS=24          # Few public proxies work, so test many at once without flooding the network.
MAX_CANDIDATES=2000 # Often fewer than 1 in 200 listed servers is both alive and safe.
SEARCH_SECONDS=90   # Give up only after this long without a usable server.
ENOUGH=4            # Stop searching once this many verified servers are found.
GRACE=3             # Seconds to look for a faster one after the first success.

def parse_candidate(raw,country):
    try:
        value=urlsplit(raw.strip())
        if value.scheme!='http' or value.username or value.password or value.path not in ('','/') or value.query or value.fragment:
            return None
        address=ipaddress.ip_address(value.hostname)
        if not address.is_global or address.version!=4 or not value.port or not 1<=value.port<=65535: return None
        url=f'http://{address}:{value.port}'
        return dict(id=hashlib.sha256(url.encode()).hexdigest()[:24],url=url,country=country,
                    protocol='http',load=None,restricted=False)
    except (ValueError,TypeError,AttributeError): return None

def session():
    client=requests.Session(); client.trust_env=False
    return client

def decode_exit_ip(body):
    if len(body)>4096: raise ValueError('Unexpected IP verification response.')
    text=body.decode('utf-8').strip() if isinstance(body,(bytes,bytearray)) else body.strip()
    try: value=json.loads(text)['ip']
    except (ValueError,TypeError,KeyError): value=text
    address=ipaddress.ip_address(value)
    if not address.is_global: raise ValueError('IP verification did not return a public address.')
    return str(address)

def exit_ip(proxy=None,timeout=(3,8),url=IP_URL):
    with session() as client:
        r=client.get(url,proxies={'http':proxy,'https':proxy} if proxy else {},
                     timeout=timeout,headers={'Cache-Control':'no-cache'})
        r.raise_for_status()
        return decode_exit_ip(r.content)

def own_ip():
    """The address without any proxy. One IP service being down is not fatal."""
    for url in HEALTH_URLS:
        try: return exit_ip(url=url)
        except (requests.RequestException,ValueError): continue
    try: socket.create_connection(('1.1.1.1',443),timeout=3).close()
    except OSError: raise ValueError('No internet connection was detected. Check your network and retry.') from None
    raise ValueError('Your internet is on, but website names are not being found (DNS). Restart your router or Wi-Fi, then retry.')

def forged(error):
    """True for a bad certificate; plain connection resets are not proof of tampering."""
    return isinstance(error,requests.exceptions.SSLError) and 'CERTIFICATE_VERIFY_FAILED' in str(error)

def check_tls(proxy,url,timeout=(2,4)):
    """Reach a site through the proxy with full certificate checks; returns the HTTP status."""
    try:
        with session() as client:
            with client.get(url,proxies={'http':proxy,'https':proxy},timeout=timeout,allow_redirects=False,stream=True) as r: return r.status_code
    except requests.exceptions.SSLError as e:
        if forged(e): raise Intercepted('This server tried to intercept secure websites, so Aurora disconnected from it.') from e
        raise

def exit_country(proxy,timeout=(2,4)):
    """Country seen by Cloudflare for this exit, or None when unknown."""
    try:
        with session() as client:
            r=client.get(COUNTRY_URL,proxies={'http':proxy,'https':proxy} if proxy else {},timeout=timeout)
            r.raise_for_status()
            values=dict(line.split('=',1) for line in r.text[:4096].splitlines() if '=' in line)
            code=values.get('loc','')
            return code if len(code)==2 and code.isalpha() and code!='XX' else None
    except (requests.RequestException,ValueError) as e:
        if forged(e): raise Intercepted('Forged certificate.') from e
        return None

def sources(country):
    return [
        ('list',f'https://cdn.jsdelivr.net/gh/proxifly/free-proxy-list@main/proxies/countries/{country}/data.json'),
        ('text',f'https://api.proxyscrape.com/v4/free-proxy-list/get?request=display_proxies&country={country.lower()}&proxy_format=protocolipport&format=text'),
        ('data',f'https://proxylist.geonode.com/api/proxy-list?country={country}&protocols=http%2Chttps&limit=100&page=1&sort_by=lastChecked&sort_type=desc')]

def fetch_source(request):
    country,kind,url=request
    try:
        with session() as client,client.get(url,timeout=(4,8),stream=True) as response:
            response.raise_for_status(); chunks=[]; size=0
            for chunk in response.iter_content(65536):
                size+=len(chunk)
                if size>5_000_000: raise ValueError('Proxy list exceeds the size limit.')
                chunks.append(chunk)
            body=b''.join(chunks).decode('utf-8-sig')
        if kind=='text': values=body.splitlines(); likely=set()
        else:
            values=[]; likely=set(); items=json.loads(body)
            for item in items['data'] if kind=='data' else items:
                raw=item.get('proxy')
                if not raw and item.get('ip') and item.get('port'):
                    raw=f"{item.get('protocol') or 'http'}://{item['ip']}:{item['port']}"
                if isinstance(raw,str):
                    values.append(raw)
                    # The lists' own quality hints only decide the order of testing.
                    if item.get('https') is True or (isinstance(item.get('upTime'),(int,float)) and item['upTime']>=80): likely.add(raw)
        return [dict(p,likely=raw in likely) for raw in values if (p:=parse_candidate(raw,country))]
    except (requests.RequestException,ValueError,TypeError,AttributeError,KeyError): return []

def discover(country=None):
    countries=[country] if country else ['US','DE','NL','GB','FR','SG','JP','CA']
    out={}
    with ThreadPoolExecutor(max_workers=12) as pool:
        for profiles in pool.map(fetch_source,[(c,kind,url) for c in countries for kind,url in sources(c)]):
            for p in profiles:
                if p['id'] not in out or p['likely']: out[p['id']]=p
    values=list(out.values()); random.shuffle(values); values.sort(key=lambda p:not p['likely'])
    return values[:MAX_CANDIDATES]

def probe_candidate(candidate,direct_ip,country=None):
    """Return the candidate with measurements, or None.

    Wrong-country exits and servers that cannot pass genuine HTTPS to Google,
    Cloudflare and another well-known site are rejected.
    """
    start=time.monotonic()
    try:
        address=exit_ip(candidate['url'],timeout=(2,4))
        if address==direct_ip: return None
        latency=round((time.monotonic()-start)*1000)
        if check_tls(candidate['url'],GOOGLE_URL)!=204: return None
        actual=exit_country(candidate['url'])
        check_tls(candidate['url'],random.choice(TLS_URLS))
        if country and actual and actual!=country: return None
        return dict(candidate,ip=address,latency_ms=latency,country=actual or candidate['country'],
                    country_verified=bool(actual))
    except (requests.RequestException,ValueError,KeyError): return None

class KnownServers:
    """Servers that worked before are tested first, which makes reconnecting quick."""
    def __init__(self,root): self.path=Path(root)/'known-proxies.json'
    def entries(self):
        try: saved=json.loads(self.path.read_text(encoding='utf-8'))
        except (OSError,ValueError): return []
        if not isinstance(saved,list): return []
        return [p for e in saved[:40] if isinstance(e,dict) and isinstance(e.get('country'),str)
                and (p:=parse_candidate(str(e.get('url')),e['country']))]
    def load(self,country=None): return [p for p in self.entries() if not country or p['country']==country]
    def remember(self,server):
        self.save([server]+[p for p in self.entries() if p['url']!=server['url']])
    def forget(self,url): self.save([p for p in self.entries() if p['url']!=url])
    def save(self,entries):
        try:
            temporary=self.path.with_suffix('.tmp')
            temporary.write_text(json.dumps([{'url':p['url'],'country':p['country']} for p in entries[:40]]),encoding='utf-8')
            temporary.replace(self.path)
        except OSError: pass  # A cache only; never fail a connection over it.

class NativeRegistry:
    KEY=r'Software\Microsoft\Windows\CurrentVersion\Internet Settings'
    def snapshot(self):
        import winreg
        from .windows_proxy import connection_options
        out={'ConnectionOptions':[connection_options(),0]}
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,self.KEY) as key:
            for name in WindowsProxy.KEYS:
                if name=='ConnectionOptions': continue
                try: value,kind=winreg.QueryValueEx(key,name); out[name]=[value,kind]
                except FileNotFoundError: out[name]=None
        return out
    def write(self,values):
        import winreg
        from .windows_proxy import connection_options
        effective=values.get('ConnectionOptions')
        if effective is not None: connection_options(effective[0])
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,self.KEY,0,winreg.KEY_SET_VALUE) as key:
            for name,value in values.items():
                if name not in WindowsProxy.KEYS: raise ValueError('Unexpected proxy setting.')
                if name=='ConnectionOptions': continue
                if value is None:
                    try: winreg.DeleteValue(key,name)
                    except FileNotFoundError: pass
                else: winreg.SetValueEx(key,name,0,value[1],value[0])
        internet=ctypes.WinDLL('wininet',use_last_error=True)
        internet.InternetSetOptionW.argtypes=[ctypes.c_void_p,wintypes.DWORD,ctypes.c_void_p,wintypes.DWORD]
        internet.InternetSetOptionW.restype=wintypes.BOOL
        for option in (39,37):
            if not internet.InternetSetOptionW(None,option,None,0): raise ctypes.WinError(ctypes.get_last_error())

def windows_exit_ip(url=IP_URL):
    """Verify the real WinINet preconfigured path, not an explicit-proxy probe."""
    if os.name!='nt': raise ValueError('Windows proxy mode requires Windows.')
    api=ctypes.WinDLL('wininet',use_last_error=True); handle=ctypes.c_void_p
    api.InternetOpenW.argtypes=[wintypes.LPCWSTR,wintypes.DWORD,wintypes.LPCWSTR,wintypes.LPCWSTR,wintypes.DWORD]
    api.InternetOpenW.restype=handle
    api.InternetOpenUrlW.argtypes=[handle,wintypes.LPCWSTR,wintypes.LPCWSTR,wintypes.DWORD,wintypes.DWORD,ctypes.c_size_t]
    api.InternetOpenUrlW.restype=handle
    api.InternetReadFile.argtypes=[handle,ctypes.c_void_p,wintypes.DWORD,ctypes.POINTER(wintypes.DWORD)]
    api.InternetReadFile.restype=wintypes.BOOL
    api.InternetSetOptionW.argtypes=[handle,wintypes.DWORD,ctypes.c_void_p,wintypes.DWORD]
    api.InternetSetOptionW.restype=wintypes.BOOL
    api.InternetCloseHandle.argtypes=[handle]; api.InternetCloseHandle.restype=wintypes.BOOL
    client=api.InternetOpenW('Aurora-IP-verification',0,None,None,0)
    if not client: raise ctypes.WinError(ctypes.get_last_error())
    request=None
    try:
        for option in (2,5,6):
            timeout=wintypes.DWORD(8000)
            api.InternetSetOptionW(client,option,ctypes.byref(timeout),ctypes.sizeof(timeout))
        headers='Accept: application/json\r\nCache-Control: no-cache\r\n'
        request=api.InternetOpenUrlW(client,url,headers,len(headers),0x80000000|0x04000000|0x00800000|0x00000200,0)
        if not request: raise ctypes.WinError(ctypes.get_last_error())
        body=bytearray(); buf=ctypes.create_string_buffer(4096); read=wintypes.DWORD()
        while True:
            if not api.InternetReadFile(request,buf,len(buf),ctypes.byref(read)): raise ctypes.WinError(ctypes.get_last_error())
            if not read.value: break
            body.extend(buf.raw[:read.value])
            if len(body)>4096: raise ValueError('Unexpected IP verification response.')
        return decode_exit_ip(body)
    finally:
        if request: api.InternetCloseHandle(request)
        api.InternetCloseHandle(client)

class WindowsProxy:
    KEYS=('ProxyEnable','ProxyServer','ProxyOverride','AutoConfigURL','ConnectionOptions')
    def __init__(self,root,registry=None,probe=None,guard=None):
        self.root=Path(root); self.journal=self.root/'proxy-recovery.json'
        self.registry=registry or NativeRegistry(); self.probe=probe or windows_exit_ip
        self.guard=guard or (lambda armed:None)
        self.original=None; self.desired=None
    def apply(self,url,direct_ip):
        candidate=parse_candidate(url,'')
        if not candidate: raise ValueError('Invalid public HTTP proxy.')
        host=urlsplit(url); endpoint=f'{host.hostname}:{host.port}'
        # Never mistake a leftover public proxy for the user's own settings.
        self.restore()
        self.original=self.registry.snapshot()
        self.desired={'ProxyEnable':[1,4],'ProxyServer':[f'http={endpoint};https={endpoint}',1],
                      'ProxyOverride':[BYPASS,1],'AutoConfigURL':None,
                      'ConnectionOptions':[[3,f'http={endpoint};https={endpoint}',BYPASS,None],0]}
        self.root.mkdir(parents=True,exist_ok=True)
        temporary=self.journal.with_suffix('.tmp')
        with temporary.open('w',encoding='utf-8') as handle:
            json.dump({'original':self.original,'desired':self.desired},handle)
            handle.flush(); os.fsync(handle.fileno())
        temporary.replace(self.journal)
        try:
            self.guard(True)
            self.registry.write(self.desired)
            address=self.probe()
            if address==direct_ip: raise ValueError('Windows is still using the direct IP. Proxy was not enabled.')
            return address
        except Exception:
            self.restore(); raise
    def restore(self):
        if self.original is None and self.journal.exists():
            try:
                saved=json.loads(self.journal.read_text(encoding='utf-8'))
                original,desired=saved['original'],saved['desired']
                if not isinstance(original,dict) or not isinstance(desired,dict): raise ValueError('Invalid journal.')
            except (ValueError,KeyError,TypeError) as e:
                self.journal.replace(self.journal.with_suffix('.damaged'))
                raise ValueError('The saved proxy settings were damaged. If websites do not load, open Settings and choose Repair internet.') from e
            self.original,self.desired=original,desired
        if self.original is not None:
            current=self.registry.snapshot()
            target=self.merge(current)
            if target!=current: self.registry.write(target)
            self.journal.unlink(missing_ok=True); self.original=None; self.desired=None
            self.guard(False)
    def merge(self,current):
        """Undo only what Aurora set; keep anything the user changed elsewhere."""
        options=current.get('ConnectionOptions'); ours=self.desired.get('ConnectionOptions')
        effective=options and ours and options[0][1]==ours[0][1]
        if current.get('ProxyServer')!=self.desired.get('ProxyServer') and not effective:
            # Either a partial activation, or a different proxy chosen by the user.
            untouched=all(current.get(k) in (self.original.get(k),self.desired.get(k)) for k in self.KEYS)
            return dict(self.original) if untouched else current
        merged={k:self.original.get(k) if current.get(k)==self.desired.get(k) else current.get(k) for k in self.KEYS}
        before=self.original.get('ConnectionOptions')
        if options and ours and before and options!=ours:
            values=[o if c==d else c for c,d,o in zip(options[0],ours[0],before[0])]
            # Flag bit 2 means "use the manual proxy": take it from before Aurora.
            values[0]=(options[0][0]&~2)|(before[0][0]&2)
            merged['ConnectionOptions']=[values,options[1]]
            merged['ProxyEnable']=self.original.get('ProxyEnable')
        return merged
    def current_proxy(self):
        """The manual proxy Windows uses now, if any."""
        values=self.registry.snapshot(); options=values.get('ConnectionOptions')
        if options: return options[0][1] if options[0][0]&2 else None
        return values['ProxyServer'][0] if (values.get('ProxyEnable') or [0])[0] and values.get('ProxyServer') else None
    def turn_off(self):
        values=self.registry.snapshot(); options=values.get('ConnectionOptions')
        values['ProxyEnable']=[0,4]
        if options: values['ConnectionOptions']=[[(options[0][0]&~2)|1]+list(options[0][1:]),options[1]]
        self.registry.write(values)
    def recover(self): self.restore()
    def is_applied(self): return self.desired is not None and self.registry.snapshot()==self.desired

class FreeProxy:
    def __init__(self,root):
        self.settings=WindowsProxy(root,guard=recovery_guard); self.active=None; self.direct_ip=None
        self.known=KnownServers(root); self.cancel=threading.Event()
    def recover(self): self.settings.recover()
    def begin(self):
        """Call before queueing connect, so an immediate Cancel is never lost."""
        self.cancel=threading.Event()
    def connect(self,country,choose,progress,exclude=()):
        cancel=self.cancel
        def check():
            if cancel.is_set(): raise Canceled('Search canceled.')
        check()
        progress(0,'Checking your direct connection…')
        self.direct_ip=own_ip(); check()
        progress(5,'Finding free servers for your destination…')
        known=[p for p in self.known.load(country) if p['id'] not in exclude]; seen={p['id'] for p in known}|set(exclude)
        errors=[]; winners=[]; first=None; total=len(known); deadline=time.monotonic()+SEARCH_SECONDS
        pool=ThreadPoolExecutor(max_workers=WORKERS)
        try:
            # Remembered servers are tested while the public lists download.
            pending={pool.submit(probe_candidate,p,self.direct_ip,country) for p in known}
            finder=pool.submit(discover,country); pending.add(finder)
            while (pending or winners) and len(errors)<8:
                check()
                if pending:
                    done,pending=wait(pending,timeout=.2,return_when=FIRST_COMPLETED)
                    for future in done:
                        value=future.result()
                        if future is finder:
                            fresh=[p for p in value if p['id'] not in seen]; total+=len(fresh)
                            if not total: raise NoServers('No public servers are listed for this destination right now. Try another country.')
                            pending|={pool.submit(probe_candidate,p,self.direct_ip,country) for p in fresh}
                        elif value:
                            winners.append(value)
                            # A remembered server that still works is used straight away.
                            first=-GRACE if value['id'] in seen else time.monotonic() if first is None else first
                if finder in pending and not winners: continue
                tested=total-len(pending-{finder})
                progress(10+int(70*tested/max(1,total)),f'Tested {tested} of {total} servers • {len(winners)} working')
                if not winners:
                    if time.monotonic()>deadline: break
                    continue
                if pending and len(winners)<ENOUGH and time.monotonic()-first<GRACE: continue
                winners.sort(key=lambda p:p['latency_ms'])
                progress(85,'Choosing the best server…')
                selected=choose(winners[:5])
                if selected['id'] not in {p['id'] for p in winners}: raise ValueError('An unknown server was selected.')
                selected=next(p for p in winners if p['id']==selected['id'])
                winners.remove(selected); check()
                progress(95,'Switching Windows to the server and checking it…')
                try:
                    address=self.settings.apply(selected['url'],self.direct_ip)
                    if address!=selected['ip']: raise ValueError('The Windows exit IP did not match the tested proxy.')
                    check()
                except Exception as error:
                    self.settings.restore()
                    if isinstance(error,Canceled): raise
                    errors.append(getattr(error,'winerror',None)); continue
                self.active=dict(selected,ip=address)
                # Keep the spare verified servers too, so the next connection is quick.
                for server in winners+[self.active]: self.known.remember(server)
                return self.active,address
        finally: pool.shutdown(wait=False,cancel_futures=True)
        if errors:
            code=next((code for code in reversed(errors) if code),None)
            detail=f' (Windows error {code})' if code else ''
            raise ValueError(f'Working servers were found, but Windows could not verify a route through them{detail}. Your previous settings were restored. Please retry.')
        raise NoServers('None of the free servers in this country are both working and safe right now.' if country else
                        f'None of the {tested} free servers tested were both working and safe. They change often, so try again in a few minutes.')
    def healthy_ip(self):
        # One slow IP service does not establish that the proxy has disconnected.
        # Retry with a different HTTPS service through the same real Windows route.
        for url in HEALTH_URLS:
            if not self.active or not self.settings.is_applied():
                raise SettingsChanged('Windows proxy settings changed outside Aurora, so it disconnected.')
            try:
                address=windows_exit_ip(url)
            except OSError as error:
                if getattr(error,'winerror',None) not in (12002,12007,12029,12030,12031):
                    raise ValueError('Windows could not securely verify the public proxy. Please choose another connection.') from error
                continue
            if address==self.direct_ip: raise ValueError('The proxy no longer masks the direct IP.')
            self.recheck_tls()
            return address
        raise ValueError('The public proxy stopped responding to both connection checks. Connect again to use another server.')
    def recheck_tls(self):
        """A server can start intercepting later, so a different site is checked each time."""
        active=self.active; url=active and active.get('url')
        if not url: return
        try: check_tls(url,random.choice((GOOGLE_URL,)+TLS_URLS))
        except Intercepted: self.known.forget(url); raise
        except requests.RequestException: pass  # One slow site is not a reason to disconnect.
    def disconnect(self):
        self.cancel.set(); self.settings.restore(); self.active=None

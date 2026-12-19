import tempfile
import unittest
from pathlib import Path
from aurora.free_proxy import BYPASS, parse_candidate, WindowsProxy

class Registry:
    def __init__(self): self.values={'ProxyEnable':[1,4],'ProxyServer':['old.example:8080',1]}
    def snapshot(self): return {k:self.values.get(k) for k in WindowsProxy.KEYS}
    def write(self,values): self.values={k:v for k,v in values.items() if v is not None}

class ProxyTests(unittest.TestCase):
    def health_client(self):
        from aurora.free_proxy import FreeProxy
        from unittest.mock import Mock
        free=FreeProxy(Path('unused')); free.active={'id':'test'}; free.direct_ip='1.1.1.1'
        free.settings=Mock(); free.settings.is_applied.return_value=True
        return free

    def timeout_error(self):
        error=OSError('simulated timeout'); error.winerror=12002
        return error

    def test_health_timeout_checks_an_independent_service_before_dropping(self):
        from unittest.mock import patch
        free=self.health_client()
        with patch('aurora.free_proxy.windows_exit_ip',side_effect=[self.timeout_error(),'9.9.9.9']) as probe:
            self.assertEqual(free.healthy_ip(),'9.9.9.9')
            self.assertEqual(probe.call_count,2)
            self.assertNotEqual(probe.call_args_list[0],probe.call_args_list[1])

    def test_repeated_health_timeouts_have_actionable_message(self):
        from unittest.mock import patch
        free=self.health_client()
        with patch('aurora.free_proxy.windows_exit_ip',side_effect=self.timeout_error()) as probe:
            with self.assertRaisesRegex(ValueError,'stopped responding'):
                free.healthy_ip()
            self.assertEqual(probe.call_count,2)

    def test_health_does_not_retry_direct_route_or_changed_settings(self):
        from unittest.mock import patch
        free=self.health_client()
        with patch('aurora.free_proxy.windows_exit_ip',return_value=free.direct_ip) as probe:
            with self.assertRaisesRegex(ValueError,'direct IP'): free.healthy_ip()
            probe.assert_called_once()
        free.settings.is_applied.return_value=False
        with patch('aurora.free_proxy.windows_exit_ip') as probe:
            with self.assertRaisesRegex(ValueError,'settings changed'): free.healthy_ip()
            probe.assert_not_called()

    def test_apply_sets_effective_connection_options_and_restores_them(self):
        with tempfile.TemporaryDirectory() as tmp:
            registry=Registry()
            registry.values['ConnectionOptions']=[[9,None,None,None],0]
            before=registry.snapshot()
            proxy=WindowsProxy(Path(tmp),registry=registry,probe=lambda:'9.9.9.9')
            proxy.apply('http://8.8.8.8:8080','1.1.1.1')
            self.assertEqual(registry.snapshot()['ConnectionOptions'],
                             [[3,'http=8.8.8.8:8080;https=8.8.8.8:8080',BYPASS,None],0])
            proxy.restore()
            self.assertEqual(registry.snapshot(),before)

    def test_ip_verification_accepts_json_and_plain_ip(self):
        from aurora.free_proxy import decode_exit_ip
        self.assertEqual(decode_exit_ip(b'{"ip":"8.8.8.8"}'),'8.8.8.8')
        self.assertEqual(decode_exit_ip(b'9.9.9.9\r\n'),'9.9.9.9')
    def test_ip_verification_rejects_private_or_malformed_response(self):
        from aurora.free_proxy import decode_exit_ip
        for body in [b'127.0.0.1',b'<html>proxy error</html>',b'{"ip":"10.0.0.1"}']:
            with self.assertRaises(ValueError): decode_exit_ip(body)
    def test_partial_registry_write_failure_rolls_back(self):
        class PartialRegistry(Registry):
            fail_once=True
            def write(self,values):
                if self.fail_once:
                    self.fail_once=False; self.values['ProxyEnable']=values['ProxyEnable']
                    self.values['ProxyOverride']=values['ProxyOverride']
                    raise OSError('Simulated partial write failure')
                super().write(values)
        with tempfile.TemporaryDirectory() as tmp:
            registry=PartialRegistry(); before=registry.snapshot()
            proxy=WindowsProxy(Path(tmp),registry=registry,probe=lambda:'9.9.9.9')
            with self.assertRaises(OSError): proxy.apply('http://8.8.8.8:8080','1.1.1.1')
            self.assertEqual(registry.snapshot(),before)
    def test_rejects_private_and_non_http_proxies(self):
        for value in ['http://127.0.0.1:8080','http://10.0.0.1:80','http://8.8.8.8:99999','socks5://8.8.8.8:80','http://user:pass@8.8.8.8:80','http://8.8.8.8:80/path']:
            self.assertIsNone(parse_candidate(value,'US'))
        self.assertEqual(parse_candidate('http://8.8.8.8:8080','US')['url'],'http://8.8.8.8:8080')
    def test_disconnect_restores_exact_previous_settings(self):
        with tempfile.TemporaryDirectory() as tmp:
            registry=Registry(); before=registry.snapshot()
            proxy=WindowsProxy(Path(tmp),registry=registry,probe=lambda:'9.9.9.9')
            self.assertEqual(proxy.apply('http://8.8.8.8:8080','1.1.1.1'),'9.9.9.9')
            self.assertNotEqual(registry.snapshot(),before)
            proxy.restore(); self.assertEqual(registry.snapshot(),before)
    def test_failed_ip_verification_rolls_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            registry=Registry(); before=registry.snapshot()
            proxy=WindowsProxy(Path(tmp),registry=registry,probe=lambda:'1.1.1.1')
            with self.assertRaises(ValueError): proxy.apply('http://8.8.8.8:8080','1.1.1.1')
            self.assertEqual(registry.snapshot(),before)
    def test_recovery_restores_settings_after_crash(self):
        with tempfile.TemporaryDirectory() as tmp:
            registry=Registry(); before=registry.snapshot()
            WindowsProxy(Path(tmp),registry=registry,probe=lambda:'9.9.9.9').apply('http://8.8.8.8:8080','1.1.1.1')
            recovered=WindowsProxy(Path(tmp),registry=registry,probe=lambda:'9.9.9.9')
            recovered.recover(); self.assertEqual(registry.snapshot(),before)
    def test_external_proxy_changes_are_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            registry=Registry(); proxy=WindowsProxy(Path(tmp),registry=registry,probe=lambda:'9.9.9.9')
            proxy.apply('http://8.8.8.8:8080','1.1.1.1')
            registry.values['ProxyServer']=['user-changed:8000',1]
            proxy.restore(); self.assertEqual(registry.values['ProxyServer'][0],'user-changed:8000')

if __name__=='__main__': unittest.main()

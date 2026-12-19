import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
import struct
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from PyQt6.QtGui import QIcon, QImage, QFont, QFontMetrics
from PyQt6.QtWidgets import QApplication, QMessageBox
from PyQt6.QtTest import QTest
from aurora.ui import Window, STYLE, flag, load_fonts
from aurora.core import COUNTRIES
from aurora.services import Store, Ollama, Tunnel

APP=QApplication.instance() or QApplication([])
load_fonts()
APP.setStyle('Fusion'); APP.setStyleSheet(STYLE)
ROOT=Path(__file__).resolve().parents[1]

class DesktopTests(unittest.TestCase):
    def test_main_window_cannot_be_resized_or_maximized(self):
        with patch.object(Window,'initialize'):
            window=Window(); window.timer.stop(); original=window.size()
            window.resize(900,1100)
            self.assertEqual(window.size(),original)
            self.assertEqual(window.minimumSize(),window.maximumSize())
            from PyQt6.QtCore import Qt
            self.assertFalse(window.windowFlags() & Qt.WindowType.WindowMaximizeButtonHint)
            window.close()
    def test_connect_without_profile_explains_next_step_even_if_ai_offline(self):
        class EmptyStore:
            def profiles(self): return []
        with patch.object(Window,'initialize'):
            window=Window(); window.timer.stop(); window.store=EmptyStore(); window.tunnel=Tunnel(window.store)
            window.connection_mode.setCurrentIndex(2)
            window.sync(); self.assertTrue(window.dial.isEnabled())
            window.dial.click()
            self.assertIn('No VPN profile',window.banner.text())
            self.assertFalse(window.busy); window.close()
    def test_model_discovery_allows_slow_local_libraries(self):
        class Reply:
            def raise_for_status(self): pass
            def json(self): return {'models':[]}
        ai=Ollama()
        with patch.object(ai.http,'get',return_value=Reply()) as get:
            self.assertEqual(ai.models(),[])
            timeout=get.call_args.kwargs['timeout']
            read_timeout=timeout[1] if isinstance(timeout,tuple) else timeout
            self.assertGreaterEqual(read_timeout,15)
            self.assertLessEqual(read_timeout,30)
    def test_routing_disables_separate_thinking_output(self):
        class Reply:
            def raise_for_status(self): pass
            def json(self): return {'response':'{"profile_id":"safe"}'}
        ai=Ollama()
        with patch.object(ai.http,'post',return_value=Reply()) as post:
            self.assertEqual(ai.choose('deepseek-r1',[{'id':'safe'}])['id'],'safe')
            self.assertIs(post.call_args.kwargs['json'].get('think'),False)
    def test_incomplete_model_response_has_actionable_error(self):
        class Reply:
            def raise_for_status(self): pass
            def json(self): return {'response':'','done_reason':'length'}
        ai=Ollama()
        with patch.object(ai.http,'post',return_value=Reply()):
            with self.assertRaisesRegex(ValueError,'another local model'):
                ai.choose('deepseek-r1',[{'id':'safe'}])
    def test_startup_reaches_ready_with_local_model(self):
        with tempfile.TemporaryDirectory() as tmp, patch('aurora.services.data_dir',return_value=Path(tmp)), patch.object(Ollama,'models',return_value=[{'name':'qwen3:4b','size':2500000000}]):
            window=Window(); window.show()
            deadline=time.monotonic()+5
            while (window.ai_state!='ready' or window.busy) and time.monotonic()<deadline: QTest.qWait(25)
            self.assertEqual(window.ai_state,'ready')
            self.assertEqual(window.model,'qwen3:4b')
            self.assertTrue(window.dial.isEnabled())
            window.timer.stop(); window.close(); APP.processEvents()
    def test_openvpn_reset_is_not_connected(self):
        with tempfile.TemporaryDirectory() as tmp:
            tunnel=Tunnel(None); tunnel.active={'protocol':'openvpn'}
            class Process:
                def poll(self): return None
            tunnel.process=Process(); tunnel.log=Path(tmp)/'session.log'
            tunnel.log.write_text('Initialization Sequence Completed\nSIGUSR1[soft,ping-restart] received\n')
            self.assertFalse(tunnel.healthy())
            tunnel.log.write_text('SIGUSR1[soft,ping-restart] received\nInitialization Sequence Completed\n')
            self.assertTrue(tunnel.healthy())
    def test_dashboard_font_has_latin_glyphs(self):
        self.assertTrue(QFontMetrics(QFont('Segoe UI',12)).inFont('A'))
    def test_icon_all_windows_sizes_decode(self):
        icon=ROOT/'aurora/assets/aurora.ico'; data=icon.read_bytes()
        self.assertEqual(struct.unpack('<HHH',data[:6]),(0,1,7))
        self.assertFalse(QIcon(str(icon)).isNull())
        for i,size in enumerate((16,24,32,48,64,128,256)):
            entry=struct.unpack('<BBBBHHII',data[6+i*16:22+i*16])
            self.assertEqual(entry[0],size%256)
            image=QImage.fromData(data[entry[7]:entry[7]+entry[6]],'PNG')
            self.assertFalse(image.isNull()); self.assertEqual(image.width(),size)
            self.assertEqual(image.pixelColor(0,0).alpha(),0)
    def test_all_country_flags_render(self):
        for code in COUNTRIES: self.assertFalse(flag(code).pixmap(30,20).isNull())
    def test_dashboard_states_and_render(self):
        with patch.object(Window,'initialize'):
            window=Window(); window.timer.stop(); window.show(); APP.processEvents()
            for state in ('Disconnected','Connecting','Connected','Error'):
                window.set_state(state); self.assertEqual(window.status.text(),state)
                self.assertFalse(window.grab().isNull())
            window.set_state('Disconnected')
            (ROOT/'docs').mkdir(exist_ok=True)
            window.grab().save(str(ROOT/'docs/dashboard.png'))
            window.close(); APP.processEvents()
    def test_store_roundtrip_and_secret_not_in_index(self):
        with tempfile.TemporaryDirectory() as tmp:
            store=Store(Path(tmp)/'data'); profile=Path(tmp)/'node.conf'
            profile.write_text('[Interface]\nPrivateKey = SECRET\nAddress = 10.0.0.2/32\n[Peer]\nPublicKey = PUBLIC\nEndpoint = example.org:51820\nAllowedIPs = 0.0.0.0/0\n')
            p=store.add(profile,'NL','Amsterdam')
            self.assertEqual(store.profiles()[0]['id'],p['id'])
            self.assertNotIn('SECRET',store.index.read_text())
            self.assertTrue(store.path(p).is_file())
    def test_ai_sends_only_metadata_and_rejects_injected_selection(self):
        class Reply:
            def raise_for_status(self): pass
            def json(self): return {'response':'{"profile_id":"evil"}'}
        ai=Ollama()
        with patch.object(ai.http,'post',return_value=Reply()) as post:
            with self.assertRaises(ValueError):
                ai.choose('local',[{'id':'safe','country':'NL','private_key':'SECRET'}])
            self.assertNotIn('SECRET',str(post.call_args))
            self.assertNotIn('private_key',str(post.call_args))
    def test_wireguard_zero_or_stale_handshake_is_not_connected(self):
        class Result: stdout='peer\t0\n'
        tunnel=Tunnel(None); tunnel.active={'id':'safe','protocol':'wireguard'}
        with patch('aurora.services.executable',return_value='wg'), patch('aurora.services.run',return_value=Result()):
            self.assertFalse(tunnel.healthy())

if __name__=='__main__': unittest.main()

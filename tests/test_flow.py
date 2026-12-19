"""Connection flow through the real window, with network and Windows calls replaced."""
import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QMessageBox

from aurora.core import Canceled, NoServers, SettingsChanged
from aurora.dialogs import ImportDialog, ProfilesDialog, SettingsDialog
from aurora.services import Tunnel
from aurora.settings import Settings
from aurora.ui import STYLE, Window, load_fonts

APP=QApplication.instance() or QApplication([])
load_fonts(); APP.setStyle('Fusion'); APP.setStyleSheet(STYLE)
SERVER=dict(id='a',url='http://8.8.8.8:80',country='US',country_verified=True,protocol='http',latency_ms=120,ip='9.9.9.9')

class FakeFree:
    def __init__(self):
        self.active=None; self.settings=SimpleNamespace(original=None); self.cancel=threading.Event()
        self.connects=0; self.excluded=None; self.error=None; self.health=lambda:'9.9.9.9'; self.hold=False
    def begin(self): self.cancel=threading.Event()
    def connect(self,country,choose,progress,exclude=()):
        self.connects+=1; self.excluded=exclude
        if self.hold and self.cancel.wait(5): raise Canceled('stop')
        if self.error: raise self.error
        self.active=dict(SERVER,id=f'server{self.connects}'); return self.active,'9.9.9.9'
    def healthy_ip(self): return self.health()
    def disconnect(self): self.cancel.set(); self.active=None

class FlowTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        with patch.object(Window,'initialize'): self.window=Window()
        w=self.window; w.timer.stop(); w.tray=None; w.store=Mock(root=Path(self.tmp.name)); w.store.profiles.return_value=[]
        w.tunnel=Tunnel(w.store); w.free=FakeFree(); w.settings=Settings(self.tmp.name); w.settings.set(proxy_consent=True,use_ai=False); w.sync()
        self.addCleanup(self.finish)
    def finish(self):
        self.window.reconnect_timer.stop(); self.window.free.cancel.set()
        self.until(lambda:not self.window.busy and not self.window.workers); self.window.free.active=None; self.window.close(); APP.processEvents()
    def until(self,condition,seconds=5):
        deadline=time.monotonic()+seconds
        while not condition() and time.monotonic()<deadline: QTest.qWait(10)
        self.assertTrue(condition())
    def connect(self): self.window.dial.click(); self.until(lambda:self.window.state=='Connected')
    def check(self): self.window.last_check=-1000; self.window.tick()

    def test_connects_without_any_ai_and_disconnects(self):
        self.window.ai_state='missing'; self.connect()
        self.assertIn('United States (verified)',self.window.detail.text()); self.assertEqual(self.window.ping.text(),'120 ms')
        self.window.dial.click(); self.until(lambda:self.window.state=='Disconnected'); self.assertIsNone(self.window.free.active)
    def test_health_check_never_blocks_disconnect(self):
        self.connect(); release=threading.Event(); self.addCleanup(release.set)
        self.window.free.health=lambda:release.wait(5) and '7.7.7.7'; self.check()
        self.assertTrue(self.window.monitoring); self.assertTrue(self.window.dial.isEnabled())
        self.window.dial.click(); self.until(lambda:self.window.state=='Disconnected')
        release.set(); self.until(lambda:not self.window.monitoring); self.assertEqual(self.window.ip.text(),'—')
    def test_cancel_returns_to_disconnected_without_an_error(self):
        self.window.free.hold=True; self.window.dial.click(); self.assertEqual(self.window.state,'Connecting')
        self.assertTrue(self.window.dial.isEnabled()); self.window.dial.click(); self.until(lambda:self.window.state=='Disconnected')
        self.assertTrue(self.window.banner.isHidden())
    def drop(self,error):
        def fail(): raise error
        self.window.free.health=fail; self.check()
    def test_drop_reconnects_to_a_different_server(self):
        self.connect(); self.drop(ValueError('gone')); self.until(lambda:self.window.reconnect_timer.isActive())
        self.window.reconnect_timer.start(1); self.until(lambda:self.window.state=='Connected')
        self.assertEqual(self.window.free.connects,2); self.assertIn('server1',self.window.free.excluded)
    def test_reconnecting_gives_up_after_three_attempts(self):
        self.connect(); self.window.free.error=ValueError('none working'); self.drop(ValueError('gone'))
        for _ in range(3): self.until(self.window.reconnect_timer.isActive); self.window.reconnect_timer.start(1); QTest.qWait(50)
        self.until(lambda:self.window.state=='Error'); self.assertEqual(self.window.free.connects,4); self.assertFalse(self.window.reconnect_timer.isActive())
    def test_cancel_while_waiting_to_reconnect(self):
        self.connect(); self.drop(ValueError('gone')); self.until(self.window.reconnect_timer.isActive)
        self.window.dial.click(); self.assertEqual(self.window.state,'Disconnected'); self.assertFalse(self.window.reconnect_timer.isActive())
    def test_never_reconnects_over_settings_the_user_changed(self):
        self.connect(); self.drop(SettingsChanged('changed')); self.until(lambda:self.window.state=='Error' and not self.window.busy)
        self.assertFalse(self.window.reconnect_timer.isActive()); self.assertEqual(self.window.free.connects,1)
    def test_try_another_server_excludes_the_current_one(self):
        self.connect(); self.window.switch_btn.click(); self.until(lambda:self.window.state=='Connected' and self.window.free.connects==2)
        self.assertIn('server1',self.window.free.excluded)
    def test_closing_while_connecting_cancels_then_closes(self):
        self.window.show(); self.window.free.hold=True; self.window.dial.click(); self.window.close()
        self.until(lambda:not self.window.isVisible()); self.assertIsNone(self.window.free.active)
    def test_closing_while_connected_disconnects_first(self):
        self.window.show(); self.connect(); self.window.close(); self.until(lambda:not self.window.isVisible()); self.assertIsNone(self.window.free.active)
    def test_country_without_servers_offers_best_available(self):
        w=self.window; w.country.setCurrentIndex(w.country.findData('NL')); w.free.error=NoServers('none'); w.dial.click(); self.until(lambda:w.state=='Error')
        self.assertFalse(w.fix_btn.isHidden()); self.assertEqual(w.country.currentData(),'NL')
        w.free.error=None; w.fix_btn.click(); self.until(lambda:w.state=='Connected')
        self.assertIsNone(w.country.currentData()); self.assertTrue(w.fix_btn.isHidden())
    def test_best_available_failure_does_not_offer_itself(self):
        self.window.free.error=NoServers('none'); self.window.dial.click(); self.until(lambda:self.window.state=='Error'); self.assertTrue(self.window.fix_btn.isHidden())
    def test_declining_consent_changes_nothing(self):
        self.window.settings.set(proxy_consent=False)
        with patch.object(QMessageBox,'question',return_value=QMessageBox.StandardButton.No): self.window.dial.click()
        self.assertEqual((self.window.state,self.window.free.connects,self.window.busy),('Disconnected',0,False))
    def test_vpn_without_client_or_rights_offers_a_fix(self):
        self.window.connection_mode.setCurrentIndex(1)
        for error,text in ((ValueError('Install openvpn or set X'),'download'),(PermissionError('admin'),'administrator')):
            with patch.object(self.window.tunnel,'requirements',side_effect=error): self.window.dial.click()
            self.assertIn(text,self.window.fix_btn.text()); self.assertFalse(self.window.fix_btn.isHidden()); self.assertEqual(self.window.state,'Disconnected')
    def test_damaged_library_is_reported_not_fatal(self):
        self.window.store.profiles.side_effect=ValueError('Profile library is damaged.'); self.window.connection_mode.setCurrentIndex(2)
        self.assertIn('damaged',self.window.banner.text())
    def test_dialogs_open(self):
        profile=dict(id='1',name='Home',country='XX',protocol='wireguard',host='h'); self.window.store.profiles.return_value=[profile]
        path=Path(self.tmp.name)/'us-1.ovpn'; path.write_text('client\nremote h 1\nauth-user-pass\n')
        single=ImportDialog(self.window,[path]); self.assertTrue(single.credentials); self.assertEqual(single.requests()[0]['country'],'US')
        self.assertEqual([r['country'] for r in ImportDialog(self.window,[path,path]).requests()],['US','US'])
        listing=ProfilesDialog(self.window); self.assertEqual(listing.list.count(),1); self.assertFalse(listing.buttons['Connect'].isEnabled())
        settings=SettingsDialog(self.window); settings.tray.setChecked(True); self.assertTrue(Settings(self.tmp.name)['close_to_tray'])
        for dialog in (single,listing,settings): self.assertFalse(dialog.grab().isNull()); dialog.close()

if __name__=='__main__': unittest.main()

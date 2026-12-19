"""Dashboard window, connection flow, notification-area icon and application entry."""
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import subprocess
import sys
import threading
import time

import requests
from PyQt6.QtCore import QObject, Qt, QTimer, QUrl, pyqtSignal, QRectF
from PyQt6.QtGui import QColor, QDesktopServices, QFont, QFontDatabase, QIcon, QPainter, QPen
from PyQt6.QtWidgets import (QApplication, QDialog, QFileDialog, QFrame, QHBoxLayout, QLabel,
    QMainWindow, QMenu, QMessageBox, QProgressBar, QPushButton, QScrollArea, QSystemTrayIcon,
    QVBoxLayout, QWidget)

from .core import COUNTRIES, Canceled, NoServers, SettingsChanged, choose_model, local_models
from .dialogs import Choice, ImportDialog, ProfilesDialog, SettingsDialog, country_box, flag
from .free_proxy import FreeProxy, own_ip
from .services import Store, Ollama, Tunnel, executable, measure, picker, public_ip
from .settings import Settings
from . import vpngate

STYLE = '''
QWidget {background:#0a1122;color:#e8efff;font-family:'Segoe UI';font-size:14px;}
QMainWindow {background:#0a1122;}
QLabel#brand {font-size:25px;font-weight:700;letter-spacing:3px;}
QLabel#muted {color:#92a6c7;}
QLabel#status {color:#63dff2;font-size:20px;font-weight:600;}
QLabel#banner {background:#372532;color:#ffd5dc;padding:14px;border-radius:10px;}
QFrame#panel {background:#111d33;border:1px solid #22334f;border-radius:14px;}
QFrame#panel QLabel {background:transparent;}
QPushButton {background:#182941;border:1px solid #304564;border-radius:10px;padding:11px 18px;}
QPushButton:hover {background:#223b59;border-color:#62dff1;}
QPushButton:disabled {color:#71819b;border-color:#202e44;}
QPushButton:focus, QComboBox:focus, QLineEdit:focus, QListWidget:focus {border:2px solid #63dff2;}
QComboBox,QLineEdit,QSpinBox,QListWidget {background:#14223b;border:1px solid #304564;border-radius:8px;padding:9px;}
QComboBox:disabled {color:#71819b;}
QListWidget::item {background:transparent;padding:8px;}
QListWidget::item:selected {background:#254461;color:#e8efff;}
QComboBox QAbstractItemView {background:#14223b;selection-background-color:#254461;}
QCheckBox:focus {color:#63dff2;}
QCheckBox::indicator {width:16px;height:16px;border:1px solid #5d789f;border-radius:4px;background:#14223b;}
QCheckBox::indicator:checked {background:#63dff2;border-color:#63dff2;}
QCheckBox::indicator:disabled {border-color:#304564;}
QCheckBox:disabled {color:#71819b;}
QToolTip {background:#14223b;color:#e8efff;border:1px solid #304564;}
QProgressBar {border:0;background:#14223b;border-radius:6px;height:12px;text-align:center;}
QProgressBar::chunk {background:#63dff2;border-radius:6px;}
'''
READY_TEXT='Choose a destination, or just press Quick connect.'
MAX_RECONNECTS=3
CHECK_SECONDS=15
log=logging.getLogger('aurora')

def load_fonts():
    # Explicit registration also supports Qt's offscreen Windows renderer,
    # which does not enumerate the native system font collection.
    if os.name=='nt' and os.environ.get('WINDIR'):
        folder=Path(os.environ['WINDIR'])/'Fonts'
        for filename in ('segoeui.ttf','segoeuib.ttf','seguisb.ttf','seguisym.ttf'):
            path=folder/filename
            if path.is_file(): QFontDatabase.addApplicationFont(str(path))

def describe(error):
    """Plain message for the user. Tool errors may contain paths, so never echo them."""
    if isinstance(error,requests.RequestException): return 'The network did not respond. Check your connection and retry.'
    if isinstance(error,subprocess.TimeoutExpired): return 'A Windows network tool took too long. Please retry.'
    if isinstance(error,subprocess.CalledProcessError): return f'A Windows network tool failed (code {error.returncode}). Restart Aurora as administrator and retry.'
    return str(error) or type(error).__name__

class Worker(QObject):
    """Runs one operation on a daemon thread, so it can never block closing the app."""
    finished = pyqtSignal(object,object)
    progress = pyqtSignal(int,str)
    def __init__(self, operation):
        super().__init__(); self.operation=operation
    def start(self): threading.Thread(target=self.run,daemon=True).start()
    def run(self):
        value=error=None
        try: value=self.operation(self.report)
        except Exception as e: error=e
        try: self.finished.emit(value,error)
        except RuntimeError: pass  # The window was already destroyed.
    def report(self,value,message):
        try: self.progress.emit(value,message)
        except RuntimeError: pass

class Dial(QPushButton):
    LABELS={'Connected':'Disconnect','Connecting':'Cancel','Error':'Try again'}
    def __init__(self):
        super().__init__(); self.setFixedSize(240,240)
        self.state='Disconnected'; self.phase=0
        self.setAccessibleName('Quick connect'); self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.timer=QTimer(self); self.timer.timeout.connect(self.animate)
    def animate(self): self.phase=(self.phase+5)%360; self.update()
    def set_state(self,state):
        self.state=state
        if state=='Connecting': self.timer.start(40)
        else: self.timer.stop()
        self.setAccessibleName(self.LABELS.get(state,'Quick connect')); self.update()
    def paintEvent(self,event):
        painter=QPainter(self); painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        color=QColor('#59edb3' if self.state=='Connected' else '#ff8fa9' if self.state=='Error' else '#63dff2')
        if not self.isEnabled(): color=QColor('#4a6078')
        for radius,alpha in ((113,12),(104,20),(96,32)):
            glow=QColor(color); glow.setAlpha(alpha)
            painter.setPen(Qt.PenStyle.NoPen); painter.setBrush(glow)
            painter.drawEllipse(QRectF(120-radius,120-radius,2*radius,2*radius))
        painter.setBrush(QColor('#1a3552' if self.underMouse() and self.isEnabled() else '#12253b'))
        painter.setPen(QPen(color,5 if self.hasFocus() else 2)); painter.drawEllipse(QRectF(34,34,172,172))
        if self.state=='Connecting':
            painter.setPen(QPen(color,4)); painter.drawArc(QRectF(23,23,194,194),self.phase*16,90*16)
        painter.setPen(QPen(color,5,Qt.PenStyle.SolidLine,Qt.PenCapStyle.RoundCap))
        painter.drawArc(QRectF(91,76,58,58),135*16,270*16)
        painter.drawLine(120,67,120,101)
        painter.setPen(QColor('#e8efff')); painter.setFont(QFont('Segoe UI',12,QFont.Weight.DemiBold))
        painter.drawText(QRectF(20,151,200,28),Qt.AlignmentFlag.AlignCenter,self.LABELS.get(self.state,'Quick connect'))

class Window(QMainWindow):
    ai_changed = pyqtSignal()
    def __init__(self,connect_now=False):
        super().__init__(); self.setWindowTitle('Aurora VPN')
        # Fit small or scaled displays; the content scrolls when it is shorter.
        screen=QApplication.primaryScreen(); available=screen.availableGeometry().height()-48 if screen else 900
        self.setFixedSize(580,max(480,min(900,available)))
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint,False); self.setAcceptDrops(True)
        self.store=None; self.tunnel=None; self.free=None; self.settings=Settings(); self.ai=Ollama()
        self.model=None; self.ai_state='checking'; self.state='Disconnected'; self.connect_now=connect_now
        self.busy=False; self.workers=set(); self.session=0; self.monitoring=False; self.current=None
        self.since=None; self.last_check=0; self.reconnects=0; self.avoid=set(); self.last_request=None
        self.canceling=False; self.closing=False; self.exiting=False; self.close_failed=False; self.loading=False; self.tray=None
        self.reconnect_timer=QTimer(self); self.reconnect_timer.setSingleShot(True); self.reconnect_timer.timeout.connect(self.reconnect)
        self.build(); self.build_tray()
        self.timer=QTimer(self); self.timer.timeout.connect(self.tick); self.timer.start(1000)
        self.sync(); QTimer.singleShot(100,self.initialize)

    # ---- Layout -------------------------------------------------------------
    def build(self):
        root=QWidget(); scroll=QScrollArea(); scroll.setWidgetResizable(True); scroll.setFrameShape(QFrame.Shape.NoFrame); scroll.setWidget(root); self.setCentralWidget(scroll)
        layout=QVBoxLayout(root); layout.setContentsMargins(32,24,32,24); layout.setSpacing(10)
        top=QHBoxLayout(); brand=QLabel('◈  AURORA'); brand.setObjectName('brand'); top.addWidget(brand); top.addStretch()
        self.settings_btn=QPushButton('Settings'); self.settings_btn.clicked.connect(self.open_settings); top.addWidget(self.settings_btn); layout.addLayout(top)
        self.engine=QLabel('○  Starting…'); self.engine.setWordWrap(True); self.engine.setObjectName('muted'); layout.addWidget(self.engine)
        self.banner=QLabel(); self.banner.setWordWrap(True); self.banner.setObjectName('banner'); self.banner.hide(); layout.addWidget(self.banner)
        self.fix_btn=QPushButton(); self.fix_btn.clicked.connect(lambda:self.fix_action and self.fix_action()); self.fix_btn.hide(); self.fix_action=None; layout.addWidget(self.fix_btn)
        self.dial=Dial(); self.dial.clicked.connect(self.toggle); layout.addWidget(self.dial,alignment=Qt.AlignmentFlag.AlignCenter)
        self.status=QLabel('Disconnected'); self.status.setObjectName('status'); self.status.setAlignment(Qt.AlignmentFlag.AlignCenter); layout.addWidget(self.status)
        self.detail=QLabel(READY_TEXT); self.detail.setWordWrap(True); self.detail.setAlignment(Qt.AlignmentFlag.AlignCenter); self.detail.setObjectName('muted'); layout.addWidget(self.detail)
        self.progress=QProgressBar(); self.progress.setTextVisible(False); self.progress.hide(); layout.addWidget(self.progress)
        self.switch_btn=QPushButton('Try another server'); self.switch_btn.clicked.connect(self.switch_server); self.switch_btn.hide(); layout.addWidget(self.switch_btn)
        panel=QFrame(); panel.setObjectName('panel'); metrics=QHBoxLayout(panel)
        self.ip=self.add_readout(metrics,'Public IP','—'); self.elapsed=self.add_readout(metrics,'Connected time','00:00:00'); self.ping=self.add_readout(metrics,'Response time','—'); layout.addWidget(panel)
        self.ip.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.connection_mode=Choice(); self.connection_mode.setAccessibleName('Connection type')
        self.connection_mode.addItem('Free web proxy • browsers and most apps','proxy')
        self.connection_mode.addItem('Free VPN • whole PC, needs OpenVPN','gate')
        self.connection_mode.addItem('My VPN profiles • WireGuard / OpenVPN','vpn'); layout.addWidget(self.connection_mode)
        self.destination=QLabel('Your destination'); self.destination.setFont(QFont('Segoe UI',12,QFont.Weight.DemiBold)); layout.addWidget(self.destination)
        self.country=country_box('Best available'); self.country.setAccessibleName('Destination country'); layout.addWidget(self.country)
        self.server=Choice(); self.server.setAccessibleName('VPN profile'); layout.addWidget(self.server)
        self.import_btn=QPushButton('Manage VPN profiles…'); self.import_btn.clicked.connect(self.manage_profiles); layout.addWidget(self.import_btn)
        self.models=Choice(); self.models.setAccessibleName('Local AI model'); self.models.hide(); layout.addWidget(self.models)
        self.library=QLabel(); self.library.setObjectName('muted'); self.library.setWordWrap(True); layout.addWidget(self.library); layout.addStretch()
        self.connection_mode.currentIndexChanged.connect(self.change_mode); self.country.currentIndexChanged.connect(self.change_country)
        self.server.currentIndexChanged.connect(self.change_server); self.models.currentTextChanged.connect(self.change_model)
        self.refresh_library()

    def add_readout(self,layout,label,value):
        col=QVBoxLayout(); caption=QLabel(label); caption.setObjectName('muted'); col.addWidget(caption)
        number=QLabel(value); number.setFont(QFont('Segoe UI',11,QFont.Weight.DemiBold)); col.addWidget(number); layout.addLayout(col); return number

    def build_tray(self):
        # Absent on systems without a notification area.
        if not QSystemTrayIcon.isSystemTrayAvailable(): return
        self.tray=QSystemTrayIcon(QApplication.windowIcon(),self); menu=QMenu(self)
        self.tray_toggle=menu.addAction('Quick connect'); self.tray_toggle.triggered.connect(self.toggle)
        menu.addAction('Open Aurora').triggered.connect(self.reveal); menu.addSeparator()
        menu.addAction('Quit').triggered.connect(self.quit)
        self.tray.setContextMenu(menu); self.tray.setToolTip('Aurora VPN • Disconnected')
        self.tray.activated.connect(lambda reason:self.reveal() if reason==QSystemTrayIcon.ActivationReason.Trigger else None); self.tray.show()
    def reveal(self): self.showNormal(); self.raise_(); self.activateWindow()
    def notify(self,message):
        if self.tray and not self.isActiveWindow(): self.tray.showMessage('Aurora VPN',message,QApplication.windowIcon(),5000)

    # ---- Startup ------------------------------------------------------------
    def initialize(self): self.job(lambda progress:Store(),self.storage_ready)
    def storage_ready(self,store):
        self.store=store; self.settings=Settings(store.root); self.tunnel=Tunnel(store); self.free=FreeProxy(store.root)
        self.loading=True
        self.connection_mode.setCurrentIndex(max(0,self.connection_mode.findData(self.settings['mode'])))
        self.country.setCurrentIndex(max(0,self.country.findData(self.settings['country'])))
        self.loading=False; self.refresh_library(); self.check_ai()
        def recover(progress):
            try: self.free.recover()
            finally: self.tunnel.recover()
        def ready(value):
            if self.connect_now or self.settings['auto_connect']: self.start_connection()
        self.job(recover,ready,self.recovery_failed)
    def recovery_failed(self,error):
        self.error(describe(error),('Restart as administrator',self.restart_as_admin) if isinstance(error,PermissionError) else None)

    # ---- Preferences and profile library --------------------------------------
    def change_setting(self,**changes):
        try: self.settings.set(**changes)
        except OSError as e: self.error('Settings could not be saved: '+describe(e))
        if 'use_ai' in changes: self.check_ai() if changes['use_ai'] else self.show_ai()
    def change_mode(self,*args):
        if not self.loading: self.change_setting(mode=self.connection_mode.currentData())
        self.refresh_library()
    def change_country(self,*args):
        if not self.loading: self.change_setting(country=self.country.currentData())
    def change_server(self,*args):
        self.country.setEnabled(self.selectable() and not self.server.currentData())
        if not self.loading: self.change_setting(server=self.server.currentData())
    def change_model(self,model):
        self.model=model or None
        if model and not self.loading: self.change_setting(model=model)
    def profiles(self):
        """Saved profiles; a damaged library is reported instead of crashing the window."""
        if not self.store: return []
        try: return self.store.profiles()
        except (OSError,ValueError) as e: self.error(describe(e)); return []
    def refresh_library(self):
        mode=self.connection_mode.currentData(); vpn=mode=='vpn'; profiles=self.profiles()
        loading,self.loading=self.loading,True
        self.server.clear(); self.server.addItem('Fastest of my profiles',None)
        for p in profiles: self.server.addItem(flag(p['country']),p['name'],p['id'])
        self.server.setCurrentIndex(max(0,self.server.findData(self.settings['server']))); self.loading=loading
        self.server.setVisible(vpn and bool(profiles)); self.import_btn.setVisible(vpn)
        self.library.setText({
            'proxy':'Servers are found and tested for you. Only apps that use Windows proxy settings are covered, and operators of free servers may log traffic. Do not use it for sensitive sign-ins.',
            'gate':'Volunteer servers from VPN Gate carry all traffic on this PC. Operators may keep logs. Needs the free OpenVPN Community app and administrator rights.',
            'vpn':f'{len(profiles)} VPN profile(s) saved.' if profiles else 'No VPN profiles yet. Select Manage VPN profiles, or drop .conf / .ovpn files on this window.'}[mode])
        self.sync()
    def change_library(self,operation):
        if not self.store: return
        try: operation(self.store)
        except (OSError,ValueError) as e: self.error(describe(e))
        self.refresh_library()
    def manage_profiles(self): ProfilesDialog(self).exec()
    def open_settings(self): SettingsDialog(self).exec()
    def import_profile(self,done=None):
        paths,_=QFileDialog.getOpenFileNames(self,'Choose VPN profiles','','VPN profiles (*.conf *.ovpn)')
        if paths: self.import_files(paths,done)
    def import_files(self,paths,done=None):
        if not self.store or self.busy: self.error('Wait for the current step to finish, then add the profiles again.'); return
        dialog=ImportDialog(self,paths)
        if dialog.exec()!=QDialog.DialogCode.Accepted: return
        files=dialog.requests()
        def add(progress):
            failures=[]
            for item in files:
                try: self.store.add(**item)
                except (OSError,ValueError) as e: failures.append(f"{item['source'].name}: {describe(e)}")
            return failures
        def added(failures):
            if len(failures)<len(files): self.connection_mode.setCurrentIndex(self.connection_mode.findData('vpn'))
            self.refresh_library()
            if failures: self.error('Not added:\n'+'\n'.join(failures[:5])+(f'\n…and {len(failures)-5} more' if len(failures)>5 else ''))
            else: self.clear_error()
            if done: done()
        self.job(add,added)
    @staticmethod
    def dropped_files(event):
        return [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile() and u.toLocalFile().lower().endswith(('.conf','.ovpn'))]
    def dragEnterEvent(self,event):
        if self.selectable() and self.dropped_files(event): event.acceptProposedAction()
    def dropEvent(self,event):
        paths=self.dropped_files(event); event.acceptProposedAction()
        # Let the drag finish first: a dialog here would freeze Explorer.
        QTimer.singleShot(0,lambda:self.import_files(paths))

    # ---- State ----------------------------------------------------------------
    def selectable(self): return not self.busy and self.state not in ('Connecting','Connected')
    def needs_cleanup(self):
        return bool((self.tunnel and self.tunnel.active) or (self.free and (self.free.active or self.free.settings.original is not None)))
    def sync(self):
        selectable=self.selectable()
        self.dial.setEnabled(bool(self.tunnel) and (self.state=='Connecting' or not self.busy) and not self.canceling)
        self.switch_btn.setVisible(self.state=='Connected'); self.switch_btn.setEnabled(not self.busy)
        for widget in (self.connection_mode,self.server,self.import_btn,self.models): widget.setEnabled(selectable)
        self.country.setEnabled(selectable and not (self.connection_mode.currentData()=='vpn' and self.server.currentData()))
        if self.tray:
            self.tray_toggle.setText(Dial.LABELS.get(self.state,'Quick connect')); self.tray_toggle.setEnabled(self.dial.isEnabled())
            self.tray.setToolTip('Aurora VPN • '+self.state)
    def set_state(self,state,detail=None):
        self.state=state; self.status.setText(state); self.dial.set_state(state)
        if detail: self.detail.setText(detail)
        self.status.setStyleSheet('color:'+('#59edb3' if state=='Connected' else '#ff8fa9' if state=='Error' else '#63dff2'))
        self.sync()
    def error(self,message,fix=None):
        """Show a problem, with a one-click fix when there is one."""
        log.warning(message); self.banner.setText(message); self.banner.show()
        self.fix_action=fix[1] if fix else None; self.fix_btn.setVisible(bool(fix))
        if fix: self.fix_btn.setText(fix[0])
    def clear_error(self): self.banner.hide(); self.fix_btn.hide(); self.fix_action=None
    def run(self,operation,done):
        """Run in the background without blocking any control."""
        worker=Worker(operation); self.workers.add(worker); worker.progress.connect(self.on_progress)
        def finish(value,error):
            self.workers.discard(worker); worker.deleteLater()
            try: done(value,error)
            except Exception as e: log.exception('Interface update failed'); self.error(describe(e))
        worker.finished.connect(finish); worker.start()
    def job(self,operation,success,failure=None):
        """Run one exclusive step: connecting, disconnecting or changing the library."""
        if self.busy: return False
        self.busy=True; self.sync()
        def done(value,error):
            self.busy=False; self.progress.hide(); self.sync()
            try:
                if error is None: success(value)
                else: (failure or (lambda e:self.error(describe(e))))(error)
            finally:
                if self.closing and not self.busy: QTimer.singleShot(0,self.close)
        self.run(operation,done); return True
    def on_progress(self,value,message):
        self.progress.show(); self.progress.setRange(0,0 if value<0 else 100)
        if value>=0: self.progress.setValue(value)
        if self.state=='Connecting':
            if not self.canceling: self.detail.setText(message)
        else: self.engine.setText(message)

    # ---- Optional local AI ------------------------------------------------------
    def ai_status(self):
        if not self.settings['use_ai']: return 'Off. Aurora connects to the fastest working server.'
        return {'checking':'Checking for Ollama…','ready':f'Ready. Using {self.model}. Prompts stay on this device.',
                'empty':'Ollama is running but has no suitable model. To add one, run: ollama pull qwen3:4b',
                'missing':'Ollama is not installed. Aurora connects to the fastest working server without it.',
                'offline':'Ollama is installed but not running. Aurora connects to the fastest working server without it.',
                'installing':'Installing Ollama…'}[self.ai_state]
    def show_ai(self):
        using=self.settings['use_ai'] and self.ai_state=='ready'; self.models.setVisible(using)
        if self.state!='Connected' and self.ai_state!='installing':
            self.engine.setText('●  Local AI will choose between working servers' if using else '●  Aurora will choose the fastest working server')
        self.ai_changed.emit()
    def check_ai(self):
        if not self.settings['use_ai'] or self.ai_state=='installing': self.show_ai(); return
        self.ai_state='checking'; self.show_ai()
        self.run(lambda progress:self.ai.models(),lambda models,error:self.ai_missing() if error else self.ai_ready(models))
    def ai_ready(self,models):
        try: selected=choose_model(models)
        except ValueError: self.ai_state='empty'; self.model=None; self.show_ai(); return
        names=[m['name'] for m in local_models(models)]
        if self.settings['model'] in names: selected=self.settings['model']
        self.loading=True; self.models.clear(); self.models.addItems(names); self.models.setCurrentText(selected); self.loading=False
        self.model=selected; self.ai_state='ready'; self.show_ai()
    def ai_missing(self):
        self.model=None
        try: executable('ollama'); self.ai_state='offline'
        except ValueError: self.ai_state='missing'
        self.show_ai()
    def offer_install(self):
        box=QMessageBox(self); box.setWindowTitle('Install Ollama?')
        box.setText('Aurora works without this. Ollama lets an AI model on your PC choose between working servers.')
        box.setInformativeText('Aurora will download the official Windows installer, verify its signature, and open it. It needs at least 4 GB plus model storage.')
        install=box.addButton('Download and install',QMessageBox.ButtonRole.AcceptRole); box.addButton('Not now',QMessageBox.ButtonRole.RejectRole); box.exec()
        if box.clickedButton()!=install: return
        self.ai_state='installing'; self.show_ai()
        def installed(models,error):
            self.progress.hide()
            if error: self.ai_missing(); self.error(describe(error))
            else: self.ai_ready(models)
        self.run(self.ai.install,installed)

    # ---- Connecting -------------------------------------------------------------
    def toggle(self):
        if not self.tunnel or self.canceling: return
        if self.state=='Connecting': self.cancel_connection(); return
        if self.busy: return
        if self.needs_cleanup(): self.stop(); return
        self.start_connection()
    def start_connection(self):
        self.reconnects=0; self.avoid=set(); self.connect_selected()
    def connect_best(self):
        if self.selectable(): self.country.setCurrentIndex(0); self.start_connection()
    def connect_profile(self,profile_id):
        if not self.selectable(): self.error('Disconnect first, then choose another profile.'); return
        self.connection_mode.setCurrentIndex(self.connection_mode.findData('vpn'))
        self.server.setCurrentIndex(max(0,self.server.findData(profile_id))); self.start_connection()
    def switch_server(self):
        if self.state!='Connected' or self.busy: return
        self.reconnects=0; self.avoid.add(self.current['host'] if 'host' in self.current else self.current['id'])
        self.set_state('Connecting','Leaving this server…'); self.since=None; self.session+=1
        def left(value): self.disconnected() if self.canceling or self.closing else self.connect_selected()
        self.job(lambda progress:self.disconnect_all(),left,self.connection_failed)
    def pick_server(self): return picker(self.ai,self.model if self.settings['use_ai'] and self.ai_state=='ready' else None)
    def connect_selected(self):
        self.clear_error(); mode=self.connection_mode.currentData()
        if self.busy or not self.tunnel: return
        if mode=='proxy': self.connect_free()
        else: self.connect_tunnel(mode)
    def connect_free(self):
        if not self.settings['proxy_consent']:
            answer=QMessageBox.question(self,'Use a free web proxy?',
                'Aurora will change your Windows proxy settings so browsers and compatible apps use a free public server. It is not a full VPN: other traffic stays direct.\n\nThe people running free servers may log connections, and servers can be slow. HTTPS sites keep their normal encryption.\n\nYour previous settings are restored when you disconnect. Continue? Aurora will remember this choice.',
                QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)
            if answer!=QMessageBox.StandardButton.Yes: self.disconnected(); return
            self.change_setting(proxy_consent=True)
        country=self.country.currentData(); pick=self.pick_server(); exclude=set(self.avoid); self.free.begin()
        self.begin('Finding a working server…')
        self.job(lambda progress:self.free.connect(country,pick,progress,exclude)+(pick.state['by_ai'],''),self.connected,self.connection_failed)
    def connect_tunnel(self,mode):
        country=self.country.currentData(); chosen=self.server.currentData() if mode=='vpn' else None; profiles=[]
        if mode=='vpn':
            saved=self.profiles()
            profiles=[p for p in saved if p['id']==chosen] if chosen else [p for p in saved if not p.get('restricted') and (not country or p['country']==country)]
            if not profiles:
                self.disconnected(); self.error('No VPN profile is available for this destination.',('Add a VPN profile…',lambda:self.import_profile())); return
            profiles=[p for p in profiles if p['host'] not in self.avoid] or profiles
        try:
            for protocol in {p['protocol'] for p in profiles} or {'openvpn'}: self.tunnel.requirements(protocol)
        except PermissionError:
            self.disconnected(); self.error('Windows needs administrator approval to create a VPN connection.',('Restart as administrator and connect',lambda:self.restart_as_admin(True))); return
        except ValueError as e:
            self.disconnected(); wireguard='wireguard' in str(e).lower() or 'install wg' in str(e).lower()
            site='https://www.wireguard.com/install/' if wireguard else 'https://openvpn.net/community-downloads/'
            self.error(f"This connection type needs the free {'WireGuard' if wireguard else 'OpenVPN Community'} app. Install it, then connect again.",('Open the official download page',lambda:QDesktopServices.openUrl(QUrl(site)))); return
        pick=self.pick_server(); avoid=set(self.avoid); self.tunnel.begin(); self.begin('Measuring servers…')
        def connect(progress):
            progress(5,'Checking your direct connection…')
            try: before=own_ip()
            except ValueError: before=None
            found=profiles
            if mode=='gate':
                progress(15,'Getting the VPN Gate server list…'); found=vpngate.servers(country)
                found=[p for p in found if p['host'] not in avoid] or found
            if self.tunnel.cancel.is_set(): raise Canceled('Connection canceled.')
            progress(25,f'Measuring {len(found)} server(s)…'); candidates=measure(found)
            # Servers that answered come first; silence can also mean ping is blocked.
            candidates.sort(key=lambda p:(p['latency_ms'] is None,p['latency_ms'] or 0))
            server=self.tunnel.connect_any(candidates,pick,progress,timeout=60 if len(candidates)==1 else 25)
            try: ip=public_ip()
            except ValueError: ip='Unavailable'
            warning='Your public IP did not change. This profile may only cover some traffic.' if before and ip==before else ''
            return server,ip,pick.state['by_ai'],warning
        self.job(connect,self.connected,self.connection_failed)
    def begin(self,message): self.session+=1; self.canceling=False; self.set_state('Connecting',message)
    def cancel_connection(self):
        if self.reconnect_timer.isActive(): self.reconnect_timer.stop(); self.disconnected(); return
        self.canceling=True; self.free.cancel.set(); self.tunnel.cancel.set()
        self.detail.setText('Canceling…'); self.sync()
    def connected(self,result):
        if self.canceling: self.stop(); return  # Canceled in the last moment of a successful connection.
        profile,ip,by_ai,warning=result; self.current=profile
        self.since=self.last_check=time.monotonic(); self.ip.setText(ip)
        value=profile.get('latency_ms'); self.ping.setText(f'{value} ms' if value is not None else 'Unknown')
        place=COUNTRIES.get(profile['country'],'Other location')
        if profile['protocol']=='http':
            detail=place+(' (verified)' if profile.get('country_verified') else ' (reported by the server list)')+' • Browsers and compatible apps'
        else: detail=place+' • '+profile['name']
        self.set_state('Connected',detail); self.engine.setText('●  Server chosen by local AI' if by_ai else '●  Fastest working server chosen')
        log.info('Connected: %s, %s',place,profile['protocol']); self.notify('Connected • '+place)
        if warning: self.error(warning)
    def connection_failed(self,error):
        canceled=self.canceling or isinstance(error,Canceled); self.canceling=False; self.since=None
        if self.needs_cleanup():
            self.set_state('Error','Cleanup is needed. Press the button to finish disconnecting.'); self.error(describe(error)); return
        if canceled: self.disconnected(); return
        if 0<self.reconnects<MAX_RECONNECTS and not self.closing: self.schedule_reconnect(); return
        failed=self.reconnects>0; self.disconnected(); self.set_state('Error','Could not connect. Press the button to try again.')
        elsewhere=isinstance(error,NoServers) and self.country.currentData()
        self.error(describe(error),('Use Best available and connect',self.connect_best) if elsewhere else None)
        if failed: self.notify('Could not reconnect. Your traffic is using your normal connection.')
    def disconnect_all(self):
        try:
            if self.free: self.free.disconnect()
        finally:
            if self.tunnel: self.tunnel.disconnect()
    def stop(self):
        self.session+=1; self.job(lambda progress:self.disconnect_all(),self.disconnected,self.connection_failed)
    def disconnected(self,value=None):
        self.since=None; self.current=None; self.canceling=False
        self.ip.setText('—'); self.ping.setText('—'); self.elapsed.setText('00:00:00')
        self.set_state('Disconnected',READY_TEXT); self.show_ai()

    # ---- Monitoring and reconnecting ----------------------------------------------
    def tick(self):
        if self.state!='Connected' or not self.since: return
        now=time.monotonic(); seconds=int(now-self.since); self.elapsed.setText(f'{seconds//3600:02}:{seconds//60%60:02}:{seconds%60:02}')
        if seconds>=60: self.reconnects=0
        if self.busy or self.monitoring or now-self.last_check<CHECK_SECONDS: return
        self.monitoring=True; session=self.session
        def monitor(progress):
            if self.free.active: return self.free.healthy_ip()
            if not self.tunnel.healthy(): raise ValueError('The VPN server stopped responding.')
            try: return public_ip()
            except ValueError: return 'Unavailable'
        def checked(ip,error):
            self.monitoring=False; self.last_check=time.monotonic()
            # The user may have disconnected or switched while this check was running.
            if session!=self.session or self.state!='Connected' or self.busy: return
            if error: self.dropped(error)
            else: self.ip.setText(ip)
        self.run(monitor,checked)
    def dropped(self,error):
        message=describe(error); log.warning('Connection lost: %s',message); self.session+=1
        again=self.settings['auto_reconnect'] and not isinstance(error,SettingsChanged) and self.reconnects<MAX_RECONNECTS
        if self.current and self.free.active: self.avoid.add(self.current['id'])
        self.since=None; self.ip.setText('—'); self.set_state('Connecting' if again else 'Error','Connection lost. Cleaning up…')
        def cleaned(value):
            if again and not self.canceling and not self.closing: self.notify('Connection lost. Reconnecting…'); self.schedule_reconnect(); return
            canceled=self.canceling; self.disconnected()
            if not canceled: self.set_state('Error','Connection lost. Press the button to connect again.'); self.error(message); self.notify('Connection lost. Your traffic is using your normal connection.')
        self.job(lambda progress:self.disconnect_all(),cleaned,self.connection_failed)
    def schedule_reconnect(self):
        self.reconnects+=1; self.set_state('Connecting',f'Reconnecting (attempt {self.reconnects} of {MAX_RECONNECTS}). Traffic is direct until then.')
        self.reconnect_timer.start(2000*self.reconnects)
    def reconnect(self): self.connect_selected()

    # ---- Help -----------------------------------------------------------------------
    def repair(self):
        if self.busy or not self.free: self.error('Wait for the current step to finish, then choose Repair internet again.'); return
        self.reconnect_timer.stop(); self.session+=1
        def repair(progress):
            self.disconnect_all(); self.free.recover(); self.tunnel.recover(); return self.free.settings.current_proxy()
        def repaired(proxy):
            self.disconnected(); self.clear_error()
            if proxy:
                answer=QMessageBox.question(self,'Turn off the Windows proxy?',f'Aurora is disconnected, but Windows is still set to use this proxy:\n\n{proxy}\n\nIf you or your workplace did not set it, turn it off.',
                    QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)
                if answer==QMessageBox.StandardButton.Yes: self.job(lambda progress:self.free.settings.turn_off(),lambda value:self.detail.setText('The Windows proxy is off.')); return
            self.detail.setText('Disconnected. No leftover Aurora settings remain.')
        self.job(repair,repaired,self.recovery_failed)
    def open_log(self):
        if self.store: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.store.root/'activity.log')))
    def restart_as_admin(self,connect=False):
        import ctypes
        arguments=['--wait']+(['--connect'] if connect else [])
        if not getattr(sys,'frozen',False): arguments=['-m','aurora']+arguments
        folder=str(Path(sys.executable).parent if getattr(sys,'frozen',False) else Path(__file__).resolve().parents[1])
        shell=ctypes.windll.shell32.ShellExecuteW; shell.restype=ctypes.c_void_p
        if (shell(None,'runas',sys.executable,subprocess.list2cmdline(arguments),folder,1) or 0)>32: self.quit()
        else: self.error('Windows did not start Aurora as administrator. Approve the Windows prompt to continue.')

    # ---- Closing -----------------------------------------------------------------------
    def quit(self): self.exiting=True; self.close()
    def closeEvent(self,event):
        if not self.exiting and self.tray and self.settings['close_to_tray']:
            event.ignore(); self.hide(); self.notify('Aurora is still running here. Right-click the icon to quit.'); return
        self.exiting=True; self.reconnect_timer.stop()
        if self.busy:
            # Stop the current step; job() closes the window as soon as it ends.
            event.ignore(); self.closing=True
            if self.state=='Connecting' and not self.canceling: self.cancel_connection()
            self.detail.setText('Closing…'); return
        if self.needs_cleanup():
            if self.close_failed:
                answer=QMessageBox.question(self,'Quit anyway?','Aurora could not disconnect cleanly. It will try again the next time it opens. Quit anyway?')
                if answer!=QMessageBox.StandardButton.Yes: event.ignore(); self.closing=self.exiting=False; return
            else:
                event.ignore(); self.closing=False; self.session+=1; self.detail.setText('Disconnecting…')
                def failed(error): self.close_failed=True; self.exiting=False; self.reveal(); self.connection_failed(error)
                self.job(lambda progress:self.disconnect_all(),lambda value:self.close(),failed); return
        self.timer.stop()
        if self.tray: self.tray.hide()
        event.accept(); QTimer.singleShot(0,QApplication.quit)
    def emergency_restore(self,*args):
        """Windows is shutting down: undo the proxy now, there is no time for the normal path."""
        try:
            if self.free: self.free.disconnect()
        except Exception: log.exception('Proxy restore at shutdown failed')

def start_logging(root):
    handler=RotatingFileHandler(root/'activity.log',maxBytes=200_000,backupCount=1,encoding='utf-8',delay=True)
    handler.setFormatter(logging.Formatter('%(asctime)s  %(message)s','%Y-%m-%d %H:%M:%S')); log.addHandler(handler); log.setLevel(logging.INFO)
    def unexpected(kind,value,trace):
        # PyQt aborts the process on an unhandled error, which would strand the proxy.
        log.error('Unexpected error',exc_info=(kind,value,trace))
    sys.excepthook=unexpected; log.info('Aurora started')

def restore_proxy():
    """--restore-proxy: undo a leftover proxy without opening a window."""
    from PyQt6.QtCore import QLockFile
    from .services import data_dir
    lock=QLockFile(str(data_dir()/'aurora.lock')); lock.setStaleLockTime(0)
    if not lock.tryLock(500): return 0  # A running Aurora owns and restores its settings.
    try: FreeProxy(data_dir()).recover(); return 0
    except Exception: return 1
    finally: lock.unlock()

def main():
    if '--restore-proxy' in sys.argv: sys.exit(restore_proxy())
    if os.name=='nt':
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('AuroraVPN.Desktop')
    from PyQt6.QtCore import QLockFile
    from PyQt6.QtNetwork import QLocalServer, QLocalSocket
    from .services import data_dir
    app=QApplication(sys.argv); app.setApplicationName('Aurora VPN'); app.setStyle('Fusion'); app.setStyleSheet(STYLE)
    app.setQuitOnLastWindowClosed(False)  # Hidden in the notification area is still running.
    load_fonts()
    app.setWindowIcon(QIcon(str(Path(__file__).parent/'assets'/'aurora.ico')))
    channel='AuroraVPN-'+os.environ.get('USERNAME','user')
    # Never expire by age: only a dead process may lose the lock.
    lock=QLockFile(str(data_dir()/'aurora.lock')); lock.setStaleLockTime(0)
    if not lock.tryLock(30_000 if '--wait' in sys.argv else 1000):
        socket=QLocalSocket(); socket.connectToServer(channel)
        if not socket.waitForConnected(1000): QMessageBox.information(None,'Aurora is already open','Aurora is already running. Look for its icon near the Windows clock.')
        return
    start_logging(data_dir()); minimized='--minimized' in sys.argv
    window=Window(connect_now='--connect' in sys.argv); app.commitDataRequest.connect(window.emergency_restore)
    QLocalServer.removeServer(channel); server=QLocalServer(); server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
    def another_launch():
        while (socket:=server.nextPendingConnection()): socket.close()
        window.reveal()
    server.newConnection.connect(another_launch); server.listen(channel)
    if not (minimized and window.tray): window.show()
    code=app.exec(); window.emergency_restore(); lock.unlock(); logging.shutdown()
    # Settings are restored. Do not linger for lookups stuck in Windows DNS, which can take minutes.
    os._exit(code)

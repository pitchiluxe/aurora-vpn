"""Dialogs and small widgets shared by the dashboard."""
from pathlib import Path

from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtGui import QColor, QFont, QIcon, QPainter, QPen, QPixmap, QPolygonF
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
    QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPushButton,
    QSpinBox, QVBoxLayout)

from .core import COUNTRIES, UNKNOWN_COUNTRY, guess_country, needs_credentials
from .settings import packaged, set_start_with_windows, starts_with_windows

BANDS = {'NL':('h','#ae1c28','#fff','#21468b'), 'DE':('h','#000','#dd0000','#ffce00'),
         'FR':('v','#002395','#fff','#ed2939'), 'IT':('v','#008c45','#fff','#cd212a'),
         'RO':('v','#002b7f','#fcd116','#ce1126'), 'BE':('v','#000','#fdda24','#ef3340'),
         'ID':('h','#ce1126','#fff'), 'PL':('h','#fff','#dc143c'), 'SG':('h','#ee2536','#fff'),
         'ES':('h','#aa151b','#f1bf00','#f1bf00','#aa151b'), 'IN':('h','#ff9933','#fff','#138808'),
         'TH':('h','#a51931','#fff','#2d2a4a','#2d2a4a','#fff','#a51931')}

def star(p, x, y, r, color):
    from math import cos, pi, sin
    p.setPen(Qt.PenStyle.NoPen); p.setBrush(QColor(color))
    p.drawPolygon(QPolygonF([QPointF(x+(r if i%2==0 else r*.4)*sin(i*pi/5), y-(r if i%2==0 else r*.4)*cos(i*pi/5)) for i in range(10)]))

def flag(code):
    """Offline vector flags rasterized at 3x resolution; no emoji font dependency."""
    pix=QPixmap(90,60); pix.fill(QColor('white')); p=QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    if code in BANDS:
        direction,*colors=BANDS[code]; size=(90 if direction=='v' else 60)/len(colors)
        for i,c in enumerate(colors):
            start,end=round(i*size),round((i+1)*size)
            if direction=='v': p.fillRect(start,0,end-start,60,QColor(c))
            else: p.fillRect(0,start,90,end-start,QColor(c))
        p.setPen(Qt.PenStyle.NoPen)
        if code=='SG':
            p.setBrush(QColor('white')); p.drawEllipse(10,5,20,20)
            p.setBrush(QColor('#ee2536')); p.drawEllipse(16,5,20,20)
            star(p,32,15,6,'white')
        elif code=='IN':
            p.setPen(QPen(QColor('#000080'),2)); p.setBrush(Qt.BrushStyle.NoBrush); p.drawEllipse(37,22,16,16)
    elif code=='JP':
        p.setPen(Qt.PenStyle.NoPen); p.setBrush(QColor('#bc002d')); p.drawEllipse(27,12,36,36)
    elif code=='KR':
        p.setPen(Qt.PenStyle.NoPen); p.setBrush(QColor('#cd2e3a')); p.drawPie(30,15,30,30,0,180*16)
        p.setBrush(QColor('#0047a0')); p.drawPie(30,15,30,30,180*16,180*16)
        p.setPen(QPen(QColor('black'),3))
        for x,y,d in ((12,14,-1),(70,14,1),(12,44,1),(70,44,-1)):
            for i in (0,5): p.drawLine(x+i,y+(i if d<0 else -i)-3*d,x+i+7,y+(i if d<0 else -i)+3*d)
    elif code=='VN':
        p.fillRect(0,0,90,60,QColor('#da251d')); star(p,45,31,18,'#ffff00')
    elif code=='BR':
        p.fillRect(0,0,90,60,QColor('#009739')); p.setPen(Qt.PenStyle.NoPen); p.setBrush(QColor('#fedd00'))
        p.drawPolygon(QPolygonF([QPointF(45,6),QPointF(83,30),QPointF(45,54),QPointF(7,30)]))
        p.setBrush(QColor('#012169')); p.drawEllipse(33,18,24,24)
    elif code in ('CH','SE','FI'):
        ground,c={'CH':('#d52b1e','white'),'SE':('#006aa7','#fecc00'),'FI':('white','#002f6c')}[code]
        p.fillRect(0,0,90,60,QColor(ground)); c=QColor(c)
        p.fillRect(38 if code=='CH' else 26,12 if code=='CH' else 0,14 if code=='CH' else 12,36 if code=='CH' else 60,c)
        p.fillRect(22 if code=='CH' else 0,23,46 if code=='CH' else 90,14 if code=='CH' else 12,c)
    elif code=='CA':
        p.fillRect(0,0,23,60,QColor('#d80621')); p.fillRect(67,0,23,60,QColor('#d80621'))
        points=[(45,10),(49,23),(55,18),(54,28),(64,25),(60,37),(49,40),(47,50),(43,50),(43,40),(30,37),(26,25),(36,28),(35,18),(41,23)]
        p.setPen(Qt.PenStyle.NoPen); p.setBrush(QColor('#d80621')); p.drawPolygon(QPolygonF([QPointF(x,y) for x,y in points]))
    elif code=='US':
        for i in range(13): p.fillRect(0,round(i*60/13),90,5,QColor('#b22234' if i%2==0 else 'white'))
        p.fillRect(0,0,38,33,QColor('#3c3b6e')); p.setPen(QColor('white'))
        for y in range(5):
            for x in range(6): p.drawPoint(3+x*6,3+y*6)
    elif code in ('GB','AU'):
        p.fillRect(0,0,90,60,QColor('#012169'))
        w=90 if code=='GB' else 46; h=60 if code=='GB' else 30
        p.setPen(QPen(QColor('white'),10 if code=='GB' else 5)); p.drawLine(0,0,w,h); p.drawLine(0,h,w,0)
        p.setPen(QPen(QColor('#c8102e'),3 if code=='GB' else 2)); p.drawLine(0,0,w,h); p.drawLine(0,h,w,0)
        p.fillRect(0,h//2-6,w,12,QColor('white')); p.fillRect(w//2-6,0,12,h,QColor('white'))
        p.fillRect(0,h//2-3,w,6,QColor('#c8102e')); p.fillRect(w//2-3,0,6,h,QColor('#c8102e'))
        if code=='AU':
            for x,y in [(62,17),(74,30),(59,42),(70,50),(23,47)]: star(p,x,y,6,'white')
    else:  # Unlisted location: a neutral globe.
        p.fillRect(0,0,90,60,QColor('#254461')); p.setPen(QPen(QColor('#e8efff'),3))
        p.drawEllipse(25,10,40,40); p.drawEllipse(37,10,16,40); p.drawLine(25,30,65,30)
    p.end(); pix.setDevicePixelRatio(3); return QIcon(pix)

class Choice(QComboBox):
    """Scrolling the page must not silently change a selection."""
    def wheelEvent(self,event): event.ignore()

def country_box(first_label=None,first_value=None):
    box=Choice()
    if first_label: box.addItem(flag(UNKNOWN_COUNTRY),first_label,first_value)
    for code,name in COUNTRIES.items(): box.addItem(flag(code),name,code)
    return box

def dialog_buttons(dialog,form):
    buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel)
    buttons.accepted.connect(dialog.accept); buttons.rejected.connect(dialog.reject); form.addRow(buttons)

class ImportDialog(QDialog):
    def __init__(self,parent,paths):
        super().__init__(parent); self.paths=[Path(p) for p in paths]; several=len(self.paths)>1
        self.setWindowTitle(f'Add {len(self.paths)} VPN profiles' if several else 'Add a VPN profile'); self.setMinimumWidth(440)
        form=QFormLayout(self)
        hint=QLabel('Use current profiles from a provider you trust. Certificates must be embedded in the file.'); hint.setWordWrap(True); form.addRow(hint)
        self.name=QLineEdit(self.paths[0].stem); self.country=country_box('Detect from file name' if several else 'Other location',UNKNOWN_COUNTRY)
        if not several:
            form.addRow('Profile name',self.name)
            self.country.setCurrentIndex(self.country.findData(guess_country(self.paths[0].stem)))
        form.addRow('Destination',self.country)
        self.username=QLineEdit(); self.password=QLineEdit(); self.password.setEchoMode(QLineEdit.EchoMode.Password)
        self.credentials=any(self.asks(p) for p in self.paths)
        if self.credentials:
            note=QLabel('This provider needs a sign-in. It is stored with the profile in your private Aurora folder, readable only by your Windows account and administrators.')
            note.setWordWrap(True); form.addRow(note)
            form.addRow('Provider username',self.username); form.addRow('Provider password',self.password)
        dialog_buttons(self,form)
    @staticmethod
    def asks(path):
        try: return path.suffix.lower()=='.ovpn' and path.stat().st_size<=2_000_000 and needs_credentials(path.read_text(encoding='utf-8-sig'))
        except (OSError,UnicodeDecodeError): return False  # Import reports the real problem.
    def requests(self):
        """Arguments for Store.add, one per file."""
        several=len(self.paths)>1; code=self.country.currentData()
        return [dict(source=p,name=p.stem if several else self.name.text().strip() or p.stem,
                     country=guess_country(p.stem) if several and code==UNKNOWN_COUNTRY else code,
                     username=self.username.text(),password=self.password.text()) for p in self.paths]

class EditDialog(QDialog):
    def __init__(self,parent,profile):
        super().__init__(parent); self.setWindowTitle('Edit profile'); self.setMinimumWidth(400); form=QFormLayout(self)
        self.name=QLineEdit(profile['name']); self.country=country_box('Other location',UNKNOWN_COUNTRY)
        self.country.setCurrentIndex(max(0,self.country.findData(profile['country'])))
        self.load=QSpinBox(); self.load.setRange(-1,100); self.load.setSpecialValueText('Unknown')
        self.load.setValue(-1 if profile.get('load') is None else profile['load'])
        self.restricted=QCheckBox('Skip this profile when choosing automatically'); self.restricted.setChecked(bool(profile.get('restricted')))
        form.addRow('Profile name',self.name); form.addRow('Destination',self.country)
        form.addRow('Provider load (%)',self.load); form.addRow(self.restricted); dialog_buttons(self,form)
        self.profile=profile
    def changes(self):
        return dict(name=(self.name.text().strip() or self.profile['name'])[:80],country=self.country.currentData(),
                    load=None if self.load.value()<0 else self.load.value(),restricted=self.restricted.isChecked())

class ProfilesDialog(QDialog):
    """Add, edit, remove or connect to saved profiles."""
    def __init__(self,window):
        super().__init__(window); self.window_=window; self.setWindowTitle('VPN profiles'); self.setMinimumSize(480,420)
        layout=QVBoxLayout(self)
        hint=QLabel('Tip: you can also drop .conf and .ovpn files anywhere on the Aurora window.'); hint.setWordWrap(True); hint.setObjectName('muted'); layout.addWidget(hint)
        self.list=QListWidget(); self.list.setAccessibleName('Saved VPN profiles'); layout.addWidget(self.list)
        self.list.itemDoubleClicked.connect(lambda item:self.connect_selected()); self.list.itemSelectionChanged.connect(self.sync)
        row=QHBoxLayout(); self.buttons={}
        for text,action in (('Add…',self.add),('Connect',self.connect_selected),('Edit…',self.edit),('Remove',self.remove)):
            button=QPushButton(text); button.setAutoDefault(False); button.clicked.connect(lambda checked,action=action:action()); row.addWidget(button); self.buttons[text]=button
        layout.addLayout(row); self.refresh()
    def selected(self):
        items=self.list.selectedItems(); return items[0].data(Qt.ItemDataRole.UserRole) if items else None
    def sync(self):
        for text in ('Connect','Edit…','Remove'): self.buttons[text].setEnabled(bool(self.selected()))
    def refresh(self):
        self.list.clear()
        for p in self.window_.profiles():
            label=f"{p['name']}  •  {COUNTRIES.get(p['country'],'Other location')}  •  {'WireGuard' if p['protocol']=='wireguard' else 'OpenVPN'}"
            item=QListWidgetItem(flag(p['country']),label+('  •  skipped' if p.get('restricted') else ''))
            item.setData(Qt.ItemDataRole.UserRole,p); self.list.addItem(item)
        self.sync()
    def add(self): self.window_.import_profile(self.refresh)
    def connect_selected(self):
        profile=self.selected()
        if profile: self.accept(); self.window_.connect_profile(profile['id'])
    def edit(self):
        profile=self.selected()
        if not profile: return
        dialog=EditDialog(self,profile)
        if dialog.exec()==QDialog.DialogCode.Accepted: self.window_.change_library(lambda store:store.update(profile['id'],**dialog.changes())); self.refresh()
    def remove(self):
        profile=self.selected()
        if not profile: return
        answer=QMessageBox.question(self,'Remove profile?',f"Remove “{profile['name']}” and its stored keys from this computer? This cannot be undone.")
        if answer==QMessageBox.StandardButton.Yes: self.window_.change_library(lambda store:store.remove(profile['id'])); self.refresh()

class SettingsDialog(QDialog):
    def __init__(self,window):
        super().__init__(window); self.window_=window; settings=window.settings
        self.setWindowTitle('Settings'); self.setMinimumWidth(460); layout=QVBoxLayout(self); layout.setSpacing(10)
        def heading(text):
            label=QLabel(text); label.setFont(QFont('Segoe UI',12,QFont.Weight.DemiBold)); layout.addWidget(label)
        def toggle(key,text,tip=''):
            box=QCheckBox(text); box.setChecked(settings[key]); box.setToolTip(tip)
            box.toggled.connect(lambda value:window.change_setting(**{key:value})); layout.addWidget(box); return box
        heading('Connection')
        self.reconnect=toggle('auto_reconnect','Reconnect automatically if the connection drops')
        self.connect_=toggle('auto_connect','Connect when Aurora opens')
        self.tray=toggle('close_to_tray','Keep running in the notification area when closed')
        self.startup=QCheckBox('Start Aurora when I sign in to Windows'); self.startup.setChecked(starts_with_windows()); self.startup.setEnabled(packaged())
        if not packaged(): self.startup.setToolTip('Available in the installed version.')
        self.startup.toggled.connect(self.change_startup); layout.addWidget(self.startup)
        heading('Local AI (optional)')
        self.ai=toggle('use_ai','Let local AI choose between working servers','When off or unavailable, Aurora picks the fastest server.')
        self.status=QLabel(); self.status.setWordWrap(True); self.status.setObjectName('muted'); layout.addWidget(self.status)
        row=QHBoxLayout(); self.retry=QPushButton('Check again'); self.retry.clicked.connect(self.check); row.addWidget(self.retry)
        self.install=QPushButton('Install Ollama…'); self.install.clicked.connect(window.offer_install); row.addWidget(self.install); layout.addLayout(row)
        heading('Help')
        row=QHBoxLayout(); repair=QPushButton('Repair internet'); repair.setToolTip('Disconnects and clears leftover proxy settings if websites do not load.'); repair.clicked.connect(self.repair); row.addWidget(repair)
        log=QPushButton('Open activity log'); log.clicked.connect(window.open_log); row.addWidget(log); layout.addLayout(row)
        for button in self.findChildren(QPushButton): button.setAutoDefault(False)
        done=QDialogButtonBox(QDialogButtonBox.StandardButton.Close); done.rejected.connect(self.reject); layout.addWidget(done)
        window.ai_changed.connect(self.refresh); self.refresh()
    def refresh(self):
        self.status.setText(self.window_.ai_status()); self.install.setVisible(self.window_.ai_state=='missing')
    def check(self): self.window_.check_ai(); self.refresh()
    def repair(self): self.accept(); self.window_.repair()
    def change_startup(self,enabled):
        try: set_start_with_windows(enabled)
        except OSError as e: QMessageBox.warning(self,'Settings',f'Windows did not allow this change: {e}')

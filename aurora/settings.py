"""Saved preferences and the per-user Windows startup entries."""
import json
import os
from pathlib import Path
import sys

DEFAULTS = dict(mode='proxy', country=None, server=None, model=None, use_ai=True,
                auto_reconnect=True, auto_connect=False, close_to_tray=False, proxy_consent=False)
MODES = ('proxy','gate','vpn')
RUN = r'Software\Microsoft\Windows\CurrentVersion\Run'
RUN_ONCE = r'Software\Microsoft\Windows\CurrentVersion\RunOnce'

class Settings:
    def __init__(self, root=None):
        self.path = Path(root) / 'settings.json' if root else None
        self.values = dict(DEFAULTS)
        if not self.path: return
        try: saved = json.loads(self.path.read_text(encoding='utf-8'))
        except (OSError, ValueError): return  # Missing or damaged: defaults are safe.
        if not isinstance(saved, dict): return
        for key, default in DEFAULTS.items():
            value = saved.get(key, default)
            if isinstance(value, bool) if isinstance(default, bool) else value is None or isinstance(value, str):
                self.values[key] = value
        if self.values['mode'] not in MODES: self.values['mode'] = 'proxy'
    def __getitem__(self, key): return self.values[key]
    def set(self, **changes):
        unknown = set(changes) - set(DEFAULTS)
        if unknown: raise KeyError(unknown.pop())
        if all(self.values[k] == v for k,v in changes.items()): return
        self.values.update(changes)
        if self.path:
            temporary = self.path.with_suffix('.tmp')
            temporary.write_text(json.dumps(self.values, indent=2), encoding='utf-8')
            temporary.replace(self.path)

def packaged(): return os.name == 'nt' and bool(getattr(sys, 'frozen', False))

def startup_value(key_path, name, command=None):
    """Write the entry, or delete it when command is None."""
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key_path) as key:
        if command: winreg.SetValueEx(key, name, 0, winreg.REG_SZ, command)
        else:
            try: winreg.DeleteValue(key, name)
            except FileNotFoundError: pass

def starts_with_windows():
    if not packaged(): return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN) as key:
            return bool(winreg.QueryValueEx(key, 'AuroraVPN')[0])
    except OSError: return False

def set_start_with_windows(enabled):
    if packaged(): startup_value(RUN, 'AuroraVPN', f'"{sys.executable}" --minimized' if enabled else None)

def recovery_guard(armed):
    """If Windows restarts while a public proxy is set, undo it at next sign-in."""
    if packaged(): startup_value(RUN_ONCE, 'AuroraVPNRestore', f'"{sys.executable}" --restore-proxy' if armed else None)

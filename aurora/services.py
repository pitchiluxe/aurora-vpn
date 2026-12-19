"""Windows integration. All entry points are called on a worker thread."""
import ctypes
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse

import requests
from .core import (Canceled, embed_credentials, fastest, needs_credentials,
                   validate_choice, validate_profile)
from .free_proxy import own_ip

CREATE_NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)

def run(args, timeout=20):
    # Tool output uses the OEM code page; undecodable bytes must not fail a connection.
    return subprocess.run(args, capture_output=True, text=True, errors='replace', timeout=timeout,
                          creationflags=CREATE_NO_WINDOW, check=True)

def system_tool(name):
    """Full System32 path, so a planted copy in the working folder never runs."""
    if os.name != 'nt': return name
    return str(Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32' / (name + '.exe'))

def is_admin(): return os.name == 'nt' and bool(ctypes.windll.shell32.IsUserAnAdmin())

def data_dir():
    root = Path(os.environ.get('LOCALAPPDATA', Path.home() / '.local' / 'share')) / 'AuroraVPN'
    root.mkdir(parents=True, exist_ok=True)
    return root

def executable(name):
    override = os.environ.get('AURORA_' + name.upper() + '_EXE')
    if override:
        path = Path(override)
        if path.is_absolute() and path.is_file(): return str(path)
        raise ValueError('The configured ' + name + ' executable does not exist.')
    relatives = {'wireguard':'WireGuard/wireguard.exe', 'wg':'WireGuard/wg.exe',
                 'openvpn':'OpenVPN/bin/openvpn.exe', 'ollama':'Ollama/ollama.exe'}
    for env in ('ProgramFiles','ProgramW6432','ProgramFiles(x86)','LOCALAPPDATA'):
        if os.environ.get(env):
            base = Path(os.environ[env])
            for rel in (relatives[name], 'Programs/' + relatives[name]):
                path = base / rel
                if path.is_file(): return str(path)
    # PATH last, and never the working folder that shutil.which adds on Windows.
    found = shutil.which(name)
    if found and Path(found).is_absolute() and Path(found).parent != Path.cwd(): return found
    raise ValueError('Install ' + name + ' or set AURORA_' + name.upper() + '_EXE to its full path.')

class Store:
    def __init__(self, root=None):
        self.root = root or data_dir()
        self.root.mkdir(parents=True, exist_ok=True)
        if os.name == 'nt':
            # Remove inherited access before writing secrets. SYSTEM is needed
            # for WireGuard tunnel services; use numeric SIDs for localization.
            import csv
            sid = next(csv.reader([run([system_tool('whoami'),'/user','/fo','csv','/nh']).stdout.strip()]))[1]
            run([system_tool('icacls'),str(self.root),'/inheritance:r','/grant:r',
                 f'*{sid}:(OI)(CI)F','*S-1-5-18:(OI)(CI)F','*S-1-5-32-544:(OI)(CI)F'])
        self.index = self.root / 'profiles.json'
        self.lock = threading.RLock()

    def profiles(self):
        if not self.index.exists(): return []
        try:
            profiles = json.loads(self.index.read_text(encoding='utf-8'))
            if not isinstance(profiles,list): raise TypeError('Invalid profile index.')
            for p in profiles:
                if not isinstance(p,dict) or not uuid.UUID(p['id']).hex == p['id']:
                    raise ValueError('Invalid profile index.')
                if p['protocol'] not in ('wireguard','openvpn'): raise ValueError('Invalid protocol.')
                if not all(isinstance(p.get(k),str) for k in ('host','country','name')): raise ValueError('Invalid profile entry.')
            return profiles
        except (KeyError, TypeError, AttributeError, ValueError) as e:
            raise ValueError('Profile library is damaged. Restore profiles.json from a backup.') from e

    def path(self, profile):
        return self.root / (profile['id'] + ('.conf' if profile['protocol']=='wireguard' else '.ovpn'))

    def save(self, profiles):
        tmp = self.index.with_suffix('.tmp')
        tmp.write_text(json.dumps(profiles, indent=2), encoding='utf-8')
        tmp.replace(self.index)

    def add(self, source, country, name, restricted=False, load=None, username='', password=''):
        source = Path(source)
        if source.stat().st_size > 2_000_000: raise ValueError('Profile is too large.')
        try: text = source.read_text(encoding='utf-8-sig')
        except UnicodeDecodeError as e: raise ValueError('The profile is not a readable text file.') from e
        if source.suffix.lower() == '.ovpn' and needs_credentials(text): text = embed_credentials(text, username, password)
        protocol, host = validate_profile(text, source.suffix)
        p = dict(id=uuid.uuid4().hex, country=country, name=name[:80], protocol=protocol,
                 host=host, restricted=restricted, load=load)
        with self.lock:
            # Read the index first: a damaged one must not leave an orphaned key file.
            profiles = self.profiles()
            self.path(p).write_text(text, encoding='utf-8')
            try: self.save(profiles + [p])
            except OSError:
                self.path(p).unlink(missing_ok=True); raise
        return p

    def update(self, profile_id, **changes):
        if set(changes) - {'name','country','load','restricted'}: raise ValueError('Unexpected profile field.')
        with self.lock:
            self.save([dict(p, **changes) if p['id'] == profile_id else p for p in self.profiles()])

    def remove(self, profile_id):
        with self.lock:
            profiles = self.profiles()
            self.save([p for p in profiles if p['id'] != profile_id])
            for p in profiles:
                if p['id'] == profile_id: self.path(p).unlink(missing_ok=True)

class Ollama:
    def __init__(self):
        self.http = requests.Session()
        self.http.trust_env = False  # never route local prompts through a proxy
        self.base = 'http://127.0.0.1:11434'

    def models(self):
        # Enumerating many large local models can take several seconds even
        # when the server is healthy. Do not misdiagnose that as missing Ollama.
        r = self.http.get(self.base + '/api/tags', timeout=(3,20))
        r.raise_for_status()
        return r.json().get('models') or []

    def choose(self, model, profiles, timeout=20):
        ids = [p['id'] for p in profiles]
        safe = [{k:p.get(k) for k in ('id','country','protocol','latency_ms','load','restricted')} for p in profiles]
        schema = {'type':'object','properties':{'profile_id':{'type':'string','enum':ids}},
                  'required':['profile_id'], 'additionalProperties':False}
        r = self.http.post(self.base + '/api/generate', json={
            'model':model,'stream':False,'think':False,'format':schema,
            'system':'Choose exactly one supplied VPN profile ID. Prefer measured low latency and low load. Null means unknown, not zero. All candidates already satisfy destination and restriction filters. Return JSON only.',
            'prompt':json.dumps(safe), 'options':{'temperature':0,'num_predict':120}}, timeout=(3,timeout))
        r.raise_for_status()
        payload=r.json()
        try:
            if payload.get('done_reason')=='length': raise ValueError('Truncated response')
            result=json.loads(payload.get('response',''))
        except (ValueError,TypeError) as e:
            raise ValueError('The AI did not finish a valid route selection. Retry or select another local model.') from e
        chosen = validate_choice(result, ids)
        return next(p for p in profiles if p['id']==chosen)

    def install(self, progress):
        if os.name != 'nt': raise ValueError('Automatic installation is available on Windows only.')
        # The latest official release asset is version-independent. No shell script execution.
        url = 'https://ollama.com/download/OllamaSetup.exe'
        with tempfile.TemporaryDirectory(prefix='AuroraOllama-') as tmp:
            installer = Path(tmp) / 'OllamaSetup.exe'
            with requests.get(url, stream=True, timeout=(10,60)) as response:
                response.raise_for_status()
                if urlparse(response.url).hostname not in ('ollama.com','github.com','objects.githubusercontent.com','release-assets.githubusercontent.com'):
                    raise ValueError('Installer redirected to an unexpected host.')
                total = int(response.headers.get('Content-Length',0))
                downloaded = 0
                with installer.open('wb') as f:
                    for chunk in response.iter_content(1024*1024):
                        f.write(chunk); downloaded += len(chunk)
                        progress(int(downloaded*90/total) if total else -1, 'Downloading Ollama…')
            progress(92, 'Checking installer signature…')
            # Path passed via environment, never interpolated into PowerShell source.
            env = dict(os.environ, AURORA_INSTALLER=str(installer))
            check = subprocess.run([str(Path(system_tool('cmd')).parent / 'WindowsPowerShell/v1.0/powershell.exe'),'-NoProfile','-NonInteractive','-Command',
                '$s=Get-AuthenticodeSignature -LiteralPath $env:AURORA_INSTALLER; if ($s.Status -ne "Valid" -or $s.SignerCertificate.Subject -notmatch "Ollama") { exit 1 }'],
                env=env, capture_output=True, timeout=30, creationflags=CREATE_NO_WINDOW)
            if check.returncode: raise ValueError('Installer signature could not be verified. Install manually from ollama.com.')
            progress(95, 'Installing Ollama. Follow the installer window…')
            result = subprocess.run([str(installer)], timeout=1800)
            if result.returncode: raise ValueError('Ollama installation was canceled or failed.')
        progress(98, 'Waiting for the local AI engine…')
        for _ in range(45):
            try:
                models = self.models(); progress(100,'Ollama installed'); return models
            except requests.RequestException: time.sleep(2)
        raise ValueError('Ollama installed but is not running. Open Ollama and select Retry.')

def picker(ai, model):
    """Route chooser: local AI when available, otherwise the fastest measured server."""
    state = {'model':model, 'by_ai':False}
    def pick(profiles):
        state['by_ai'] = False
        if state['model'] and len(profiles) > 1:
            try:
                chosen = ai.choose(state['model'], profiles)
                state['by_ai'] = True
                return chosen
            # A slow or confused model must not block connecting; do not ask it again.
            except (requests.RequestException, ValueError, TypeError): state['model'] = None
        return fastest(profiles)
    pick.state = state
    return pick

def latency(host, tcp_port=None):
    """Milliseconds, or None when unknown. TCP is used when the server port is TCP."""
    start = time.monotonic()
    try:
        if tcp_port:
            with socket.create_connection((host,tcp_port), timeout=2): return round((time.monotonic()-start)*1000)
        if os.name != 'nt':
            run(['ping','-c','1','-W','2',host], timeout=4)
            return round((time.monotonic()-start)*1000)
        # Windows ping exits 0 even for "Destination host unreachable", which has no time value.
        output = run([system_tool('ping'),'-n','1','-w','1500',host], timeout=4).stdout
        reply = re.search(r'[=<]\s*(\d+)\s*ms', output)
        return int(reply[1]) if reply else None
    except (OSError, ValueError, subprocess.SubprocessError): return None

def measure(profiles):
    with ThreadPoolExecutor(max_workers=16) as pool:
        values = list(pool.map(lambda p:latency(p['host'],p.get('tcp_port')), profiles))
    return [dict(p, latency_ms=value) for p,value in zip(profiles, values)]

def public_ip(): return own_ip()

class Tunnel:
    def __init__(self, store):
        self.store = store
        self.active = None
        self.process = None
        self.log = None
        self.established = False
        self.cancel = threading.Event()
        # Health checks read the log that disconnect deletes, so they never overlap.
        self.lock = threading.RLock()

    def begin(self):
        """Call before queueing a connection, so an immediate Cancel is never lost."""
        self.cancel = threading.Event()

    @property
    def journal(self): return self.store.root / 'tunnel-recovery.json'

    def requirements(self, protocol):
        """Raise a clear message before any network work if a tunnel cannot start."""
        if os.name != 'nt': raise ValueError('VPN execution requires Windows.')
        executable(protocol)
        if protocol == 'wireguard': executable('wg')
        if not is_admin(): raise PermissionError('Restart Aurora as administrator to manage VPN adapters.')

    def service_exists(self, profile_id):
        try: run([system_tool('sc'),'query','WireGuardTunnel$'+profile_id], timeout=10); return True
        except subprocess.CalledProcessError as e:
            if e.returncode == 1060: return False
            raise

    def write_journal(self):
        saved = {k:self.active[k] for k in ('id','protocol')}
        saved.update(pid=self.process.pid if self.process else None, temporary=bool(self.active.get('temporary')))
        self.journal.write_text(json.dumps(saved), encoding='utf-8')

    def recover(self):
        """Clean up a tunnel left behind by a crash or forced shutdown."""
        if not self.journal.exists(): return
        try:
            saved = json.loads(self.journal.read_text(encoding='utf-8'))
            if uuid.UUID(saved['id']).hex != saved['id'] or saved['protocol'] not in ('wireguard','openvpn'): raise ValueError('Invalid journal.')
            pid = int(saved.get('pid') or 0)
        except (ValueError, KeyError, TypeError, AttributeError):
            self.journal.unlink(missing_ok=True); return
        if saved['protocol'] == 'wireguard': running = self.service_exists(saved['id'])
        else:
            listing = run([system_tool('tasklist'),'/fi',f'PID eq {pid}','/fo','csv','/nh']).stdout if pid else ''
            running = 'openvpn.exe' in listing.lower()
        if running:
            if not is_admin():
                raise PermissionError('A VPN tunnel from the last session is still running. Restart Aurora as administrator to close it.')
            if saved['protocol'] == 'wireguard': run([executable('wireguard'),'/uninstalltunnelservice',saved['id']], timeout=30)
            else: run([system_tool('taskkill'),'/pid',str(pid),'/f'])
        if saved.get('temporary'): self.store.path(saved).unlink(missing_ok=True)
        (self.store.root / 'session.log').unlink(missing_ok=True)
        self.journal.unlink(missing_ok=True)

    def connect(self, p, timeout=60):
        self.requirements(p['protocol'])
        if self.active: raise ValueError('Disconnect the current tunnel first.')
        self.recover()
        path = self.store.path(p)
        if p.get('temporary'): path.write_text(p['config'], encoding='utf-8')
        validate_profile(path.read_text(encoding='utf-8'), path.suffix)
        self.established = False
        # Claim cleanup responsibility before a potentially partial start.
        self.active = p
        self.write_journal()
        if p['protocol']=='wireguard':
            run([executable('wireguard'),'/installtunnelservice',str(path)], timeout=45)
        else:
            self.log = self.store.root / 'session.log'
            self.log.write_text('',encoding='utf-8')
            self.process = subprocess.Popen([executable('openvpn'),'--config',str(path),'--script-security','1',
                '--auth-nocache','--remote-cert-tls','server','--verb','3','--log',str(self.log)],
                stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                creationflags=CREATE_NO_WINDOW)
            self.write_journal()
        deadline = time.monotonic()+timeout
        while time.monotonic() < deadline:
            if self.healthy():
                self.established=True
                return p
            if self.cancel.wait(1): raise Canceled('Connection canceled.')
        raise ValueError(f'The server did not complete its handshake within {timeout} seconds.')

    def connect_any(self, candidates, choose, progress, attempts=4, timeout=25):
        """Try servers in preferred order until one completes its handshake."""
        remaining = list(candidates); error = None
        for number in range(min(attempts,len(remaining))):
            if self.cancel.is_set(): raise Canceled('Connection canceled.')
            chosen = choose(remaining[:8])
            remaining = [p for p in remaining if p['id'] != chosen['id']]
            progress(40+number*12, f"Connecting to {chosen['name']} (attempt {number+1})…")
            try: return self.connect(chosen, timeout)
            except Exception as e:
                self.teardown()  # Not disconnect(): that would cancel the next attempt.
                if isinstance(e,(Canceled,PermissionError)): raise
                error = e
        if len(candidates) == 1: raise error
        raise ValueError('The VPN servers did not respond. Retry or choose another country.') from error

    def healthy(self):
        with self.lock: return self.check()

    def check(self):
        if not self.active: return False
        if self.active['protocol']=='wireguard':
            try:
                result = run([executable('wg'),'show',self.active['id'],'latest-handshakes'],timeout=5)
            except subprocess.SubprocessError:
                return False
            now = time.time()
            return any(len(parts:=line.split())==2 and 0 < now-int(parts[1]) < 180
                       for line in result.stdout.splitlines())
        if self.process is None or self.process.poll() is not None:
            raise ValueError('OpenVPN stopped. Check your credentials and provider profile.')
        with self.log.open('rb') as handle:
            handle.seek(0,2)
            handle.seek(max(0,handle.tell()-65536))
            text=handle.read().decode('utf-8',errors='replace')
        if 'AUTH_FAILED' in text: raise ValueError('Provider authentication failed. Import a current inline credential profile.')
        # A reconnect/reset after initialization is not an active connection.
        initialized = text.rfind('Initialization Sequence Completed')
        reset = max(text.rfind('SIGUSR1'),text.rfind('Restart pause'),text.rfind('Connection reset'))
        return initialized >= 0 and initialized > reset

    def disconnect(self):
        self.cancel.set()
        self.teardown()

    def teardown(self):
        with self.lock:
            if self.process:
                if self.process.poll() is None:
                    self.process.terminate()
                    try: self.process.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        self.process.kill(); self.process.wait(timeout=5)
                self.process=None
            if self.active and self.active['protocol']=='wireguard':
                try: run([executable('wireguard'),'/uninstalltunnelservice',self.active['id']],timeout=30)
                except subprocess.CalledProcessError:
                    # Nothing to remove when installation failed part-way.
                    if self.service_exists(self.active['id']): raise
            if self.active:
                if self.active.get('temporary'): self.store.path(self.active).unlink(missing_ok=True)
                self.journal.unlink(missing_ok=True)
            self.active=None
            self.established=False
            if self.log: self.log.unlink(missing_ok=True); self.log=None

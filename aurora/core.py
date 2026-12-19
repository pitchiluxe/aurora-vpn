"""Pure validation: no model output or imported profile can become a command."""
import re
import shlex

COUNTRIES = {'US':'United States', 'CA':'Canada', 'GB':'United Kingdom',
             'DE':'Germany', 'NL':'Netherlands', 'FR':'France', 'JP':'Japan',
             'CH':'Switzerland', 'SE':'Sweden', 'AU':'Australia',
             'BE':'Belgium', 'BR':'Brazil', 'ES':'Spain', 'FI':'Finland',
             'ID':'Indonesia', 'IN':'India', 'IT':'Italy', 'KR':'South Korea',
             'PL':'Poland', 'RO':'Romania', 'SG':'Singapore', 'TH':'Thailand',
             'VN':'Vietnam'}
UNKNOWN_COUNTRY = 'XX'

class Canceled(ValueError):
    """The user stopped the operation; this is not a failure."""

class NoServers(ValueError):
    """No safe free server was found for the chosen destination."""

class Intercepted(ValueError):
    """The server presented a forged certificate, so it can read or alter traffic."""

class SettingsChanged(ValueError):
    """The user or another app replaced the proxy; never reconnect over that."""

# Deliberately narrow: inline credentials/certificates only, no file references,
# execution hooks, management overrides, providers, logging paths or nested config.
OVPN_OPTIONS = set('''client dev proto remote remote-random remote-random-hostname resolv-retry nobind
    persist-key persist-tun remote-cert-tls verify-x509-name cipher data-ciphers data-ciphers-fallback
    ncp-ciphers auth auth-nocache tls-client tls-version-min tls-version-max tls-cipher tls-ciphersuites
    tls-cert-profile tls-groups key-direction verb mute mute-replay-warnings explicit-exit-notify
    redirect-gateway route route-ipv6 route-metric route-delay route-nopull dhcp-option tun-mtu
    tun-mtu-extra mssfix sndbuf rcvbuf reneg-sec reneg-bytes hand-window ping ping-restart ping-exit
    ping-timer-rem inactive keepalive pull pull-filter block-outside-dns auth-retry connect-retry
    connect-timeout server-poll-timeout port rport float fast-io topology comp-lzo compress
    allow-compression register-dns'''.split())
INLINE = {'ca','cert','key','tls-auth','tls-crypt','tls-crypt-v2','auth-user-pass'}
WG_KEYS = {'interface': {'privatekey','address','dns','listenport','mtu'},
           'peer': {'publickey','presharedkey','allowedips','endpoint','persistentkeepalive'}}

def check_host(host):
    # Hosts are passed to ping, so they must never look like an option.
    if not re.fullmatch(r'[A-Za-z0-9:][A-Za-z0-9._:%-]{0,252}', host or ''):
        raise ValueError('The profile has an invalid server address.')
    return host

def validate_wireguard(text):
    section = ''
    found = {}
    for raw in text.splitlines():
        line = raw.split('#',1)[0].strip()
        if not line or line.startswith(';'): continue
        if line.startswith('['):
            section = line.strip('[]').strip().lower()
            if section not in WG_KEYS: raise ValueError('Unsupported WireGuard section.')
            continue
        key, separator, value = line.partition('=')
        key = key.strip().lower()
        if section not in WG_KEYS or key not in WG_KEYS[section]:
            # Echo the name only when it is a plain word, never profile values.
            raise ValueError('Unsupported WireGuard directive: ' + (key if separator and re.fullmatch('[a-z0-9]{1,30}',key) else 'unreadable line'))
        if value.strip(): found.setdefault((section,key), value.strip())
    if ('interface','privatekey') not in found:
        raise ValueError('WireGuard profile requires an Interface and PrivateKey.')
    if ('peer','endpoint') not in found: raise ValueError('WireGuard profile requires a peer endpoint.')
    if ('peer','publickey') not in found: raise ValueError('WireGuard profile requires a peer PublicKey.')
    return 'wireguard', check_host(found['peer','endpoint'].rsplit(':',1)[0].strip('[]'))

def validate_openvpn(text, credentials=False):
    block = None
    host = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(('#',';')): continue
        if block:
            if line == '</' + block + '>': block = None
            continue
        if line.startswith('<') and line.endswith('>'):
            block = line[1:-1]
            if block not in INLINE: raise ValueError('Unsupported inline block.')
            continue
        try: parts = shlex.split(line, comments=True, posix=True)
        except ValueError as e: raise ValueError('The OpenVPN profile has an unreadable line.') from e
        if not parts: continue
        # "setenv opt X" only marks X as optional; X itself is still checked.
        if parts[:2] == ['setenv','opt']: parts = parts[2:] or ['']
        if parts[:2] == ['setenv','CLIENT_CERT']: continue
        option = parts[0].removeprefix('--')
        if option == 'auth-user-pass' and len(parts) == 1:
            if credentials: continue
            raise ValueError('This profile needs your provider username and password. Import it again and enter them.')
        if option not in OVPN_OPTIONS: raise ValueError('Unsupported OpenVPN directive: ' + option[:40] + '. Use a self-contained inline profile.')
        if option == 'remote' and len(parts) > 1 and host is None: host = parts[1]
    if block: raise ValueError('Unclosed inline certificate block.')
    if not host: raise ValueError('OpenVPN profile requires a remote server.')
    return 'openvpn', check_host(host)

def validate_profile(text, suffix, credentials=False):
    if len(text) > 2_000_000 or '\x00' in text:
        raise ValueError('Profile is too large or contains invalid characters.')
    if suffix.lower() == '.conf': return validate_wireguard(text)
    if suffix.lower() != '.ovpn': raise ValueError('Choose a .conf or .ovpn profile.')
    return validate_openvpn(text, credentials)

def needs_credentials(text):
    """True for a bare auth-user-pass line outside any inline block."""
    block = False
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith('</'): block = False
        elif line.startswith('<'): block = True
        elif not block and line.split('#')[0].strip() == 'auth-user-pass': return True
    return False

def embed_credentials(text, username, password):
    if not username or not password or any(c in username + password for c in '\r\n\x00'):
        raise ValueError('Enter the username and password from your VPN provider.')
    if '</auth-user-pass>' in (username, password): raise ValueError('Those credentials cannot be stored in a profile.')
    out = []
    block = False
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith('</'): block = False
        elif line.startswith('<'): block = True
        elif not block and line.split('#')[0].strip() == 'auth-user-pass': continue
        out.append(raw)
    return '\n'.join(out + ['<auth-user-pass>', username, password, '</auth-user-pass>', ''])

def guess_country(name):
    """Best-effort label from a provider file name; the user can change it."""
    lowered = re.sub(r'[^a-z]+', ' ', name.lower()).strip()
    for code, country in COUNTRIES.items():
        if re.search(r'\b' + country.lower() + r'\b', lowered): return code
    aliases = {'uk':'GB', 'usa':'US'}
    tokens = re.findall(r'[A-Za-z]+', name)
    for index, token in enumerate(tokens):
        # Codes such as "in" or "it" are words too: trust them first or in capitals.
        if index == 0 or token.isupper():
            code = aliases.get(token.lower(), token.upper())
            if code in COUNTRIES: return code
    return UNKNOWN_COUNTRY

def local_models(models):
    """Local text models only; embedding models cannot choose a route."""
    out = []
    for m in models:
        name = m.get('name','').lower()
        if m.get('size',0) <= 0 or 'cloud' in name or 'embed' in name: continue
        if m.get('capabilities') and 'completion' not in m['capabilities']: continue
        out.append(m)
    return out

def choose_model(models):
    local = local_models(models)
    if not local: raise ValueError('No local model installed. Run: ollama pull qwen3:4b, then retry.')
    # Prefer a useful 1.5–6 GB text model; recency breaks ties. This is a heuristic,
    # not a claim that model names alone establish capability.
    return max(local, key=lambda m: ('vision' not in (m.get('capabilities') or []),
                                     1_500_000_000 <= m['size'] <= 6_000_000_000,
                                     m.get('modified_at',''), -m['size']))['name']

def validate_choice(result, ids):
    if not isinstance(result, dict) or set(result) != {'profile_id'} or result['profile_id'] not in ids:
        raise ValueError('AI returned an invalid route. Retry or choose another model.')
    return result['profile_id']

def fastest(profiles):
    """Deterministic choice used whenever local AI is off, missing or too slow."""
    return min(profiles, key=lambda p: (p.get('latency_ms') is None, p.get('latency_ms') or 0,
                                        50 if p.get('load') is None else p['load']))

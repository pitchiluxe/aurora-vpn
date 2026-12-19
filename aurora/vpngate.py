"""VPN Gate: free volunteer OpenVPN servers (University of Tsukuba project).

Configurations arrive over certificate-verified HTTPS and still pass the same
strict profile validation as files the user imports.
"""
import base64
import binascii
import csv
import uuid

import requests
from .core import COUNTRIES, validate_profile
from .free_proxy import session

LIST_URL = 'https://www.vpngate.net/api/iphone/'

def parse(text):
    out = []
    for row in csv.reader(text.splitlines()):
        if len(row) != 15 or row[0].startswith(('#','*')): continue
        try:
            score = int(row[2] or 0)
            config = base64.b64decode(row[14], validate=True).decode('utf-8')
            protocol, host = validate_profile(config, '.ovpn')
        except (ValueError, binascii.Error): continue
        tcp = None
        for line in config.splitlines():
            parts = line.split()
            if parts[:1] == ['remote'] and len(parts) > 2 and parts[2].isdigit(): tcp = int(parts[2])
        if 'proto tcp' not in config: tcp = None
        code = row[6].upper()
        out.append(dict(id=uuid.uuid4().hex, country=code, name='VPN Gate ' + COUNTRIES.get(code,row[5])[:40],
                        protocol=protocol, host=host, tcp_port=tcp, load=None, restricted=False,
                        score=score, config=config, temporary=True))
    return sorted(out, key=lambda p:-p['score'])

def servers(country=None):
    try:
        with session() as client, client.get(LIST_URL, timeout=(5,20), stream=True) as response:
            response.raise_for_status()
            body = bytearray()
            for chunk in response.iter_content(65536):
                body.extend(chunk)
                if len(body) > 10_000_000: raise ValueError('The VPN Gate list exceeds the size limit.')
    except requests.RequestException as e:
        raise ValueError('The VPN Gate server list did not respond. Retry, or use Free Windows proxy mode.') from e
    found = parse(body.decode('utf-8','replace'))
    if not found: raise ValueError('VPN Gate returned no usable servers. Retry in a few minutes.')
    matching = [p for p in found if not country or p['country'] == country]
    if not matching:
        names = sorted({COUNTRIES.get(p['country'],p['country']) for p in found})
        raise ValueError('VPN Gate has no server there right now. Available: ' + ', '.join(names) + '.')
    return matching[:20]

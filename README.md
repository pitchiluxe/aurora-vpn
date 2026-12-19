# Aurora VPN

A Windows app that connects you through a free web proxy, a free VPN server, or your own WireGuard/OpenVPN profiles. Press **Quick connect**; no account or AI model is required.

## Connection types

| Type | Covers | Needs |
| --- | --- | --- |
| **Free web proxy** (default) | Browsers and apps that use Windows proxy settings | Nothing |
| **Free VPN** (VPN Gate) | Whole PC | OpenVPN Community, administrator approval |
| **My VPN profiles** | Whatever the profile routes | WireGuard or OpenVPN Community, administrator approval |

**The free web proxy is not a full VPN.** UDP, games and apps with their own network settings stay direct. Public proxy and VPN Gate operators are strangers who may log traffic. HTTPS sites keep their normal encryption; Aurora never disables certificate checks. **If your browser shows a certificate or privacy warning while connected, disconnect and do not continue past it.** Do not use free servers for sensitive sign-ins.

Aurora asks once before changing Windows proxy settings. The previous settings are saved first and restored on disconnect, exit, failed activation, Windows shutdown, or the next launch after a crash. In the installed version, a one-time sign-in entry also restores them if the PC restarts while connected. Proxy changes you make yourself are kept. Local network addresses always stay direct.

## Features

- Tests public servers 24 at a time, most promising first, for up to 90 seconds. Safe servers it finds are remembered and tried first next time.
- If a country has no usable server, one click switches to **Best available** and connects.
- Checks the exit country through Cloudflare. "Verified" means Cloudflare saw that country; otherwise it is the public list's claim.
- Rejects servers that forge certificates: each must pass genuine HTTPS to Google, Cloudflare and another well-known site, and is rechecked while connected. This cannot catch a server that targets only sites Aurora does not check.
- **Cancel** at any point, and **Try another server** while connected.
- Reconnects automatically, up to three times, to a different proxy. Traffic is direct in between.
- Notification-area icon, connect on open, start with Windows (installed version).
- Profiles: import several files or drag and drop, provider username/password, edit, remove, or pick one server.
- One-click fixes: restart as administrator, open the official client download.
- **Settings > Repair internet** disconnects and can turn off a leftover proxy. **Open activity log** shows recent events; IP addresses are not logged.
- Optional local AI: if Ollama runs, a model on your PC picks between working servers. If it is off, slow or wrong, Aurora uses the fastest server.

## Install

Download `AuroraVPN-Setup-1.1.2-x64.exe` from the [Releases page](https://github.com/pitchiluxe/aurora-vpn/releases) and run it. It installs for your account with Start menu and desktop shortcuts, and upgrades earlier versions. Python is not required. The build is unsigned. Profiles and settings are kept when uninstalling.

From source (Python 3.11+, 64-bit):

```powershell
powershell -ExecutionPolicy Bypass -File .\run.ps1
```

VPN clients: https://openvpn.net/community-downloads/ (OpenVPN Connect is a different product and is not supported) and https://www.wireguard.com/install/.

## Supported profiles

- WireGuard `.conf` with a private key, peer public key and endpoint. Scripts and hooks are rejected. Use a full-tunnel profile for whole-device coverage.
- OpenVPN `.ovpn` with certificates embedded. File references, scripts, plugins and unknown directives are rejected. Profiles that ask for a username and password are supported; one-time codes are not.

Profiles, keys and provider passwords are stored in `%LOCALAPPDATA%\AuroraVPN`, restricted by Windows permissions to you, administrators and SYSTEM. They are **not encrypted at rest**. Custom program locations: `AURORA_WIREGUARD_EXE`, `AURORA_WG_EXE`, `AURORA_OPENVPN_EXE`, `AURORA_OLLAMA_EXE`.

## Limits

There is no firewall kill switch and no DNS or IPv6 leak protection. If a connection drops, traffic returns to your normal connection. WireGuard needs a recent handshake, so an idle split-tunnel profile without `PersistentKeepalive` can appear stale after 180 seconds. Aurora warns when a VPN connects but your public IP does not change. This is not an audited privacy product. During heavy testing, new connections on the test PC stalled once; the cause is unknown. Later tests passed with the Portmaster firewall running.

Services contacted: Proxifly (via jsDelivr), ProxyScrape and Geonode for server lists; vpngate.net; api.ipify.org and checkip.amazonaws.com for your public IP; Cloudflare for exit country; Google, Wikipedia, GitHub, Microsoft, Mozilla and Python.org to check a server's HTTPS; ollama.com only if you install Ollama.

## Source layout

```text
aurora/
  core.py            Profile validation, countries, server and model choice
  free_proxy.py      Server search, testing, Windows proxy switching and recovery
  vpngate.py         VPN Gate server list
  services.py        Profile store, Ollama, latency, tunnel control and recovery
  settings.py        Preferences and Windows startup entries
  windows_proxy.py   Native Windows proxy API
  dialogs.py         Import, profiles, settings, flags
  ui.py              Dashboard, connection flow, tray icon
tests/  tools/  installer/
```

## Test and build

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Tests never change the real proxy, start tunnels or request administrator rights. To build the installer (needs Inno Setup 6):

```powershell
.\.venv\Scripts\python.exe -m pip install "pyinstaller>=6.20,<7"
.\build-installer.ps1
```

Set the version in `aurora/__init__.py`, `installer/aurora.iss` and `installer/version-info.txt`.

## License

GPL-3.0, see [LICENSE](LICENSE). Aurora uses PyQt6, which is available under GPL-3.0 or a commercial license.

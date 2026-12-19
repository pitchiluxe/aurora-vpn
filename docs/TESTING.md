# Version 1.1.2

In a live sample of 923 listed servers, 897 were unreachable, 12 forged certificates and 4 were usable. The old limit of 300 random servers therefore often found none. The search now orders servers by the lists' own quality hints, runs for up to 90 seconds and remembers every safe server found.

Automated: 90 tests.

# Version 1.1.1

Security fix. In 1.1.0 a server only had to pass certificate checks for an IP-lookup site. A live Netherlands server passed that check while presenting forged certificates ("Internal Proxy CA") for Google, GitHub, Wikipedia and Cloudflare; Chrome blocked it. Servers must now pass genuine HTTPS to Google, Cloudflare and one other well-known site, and are rechecked while connected.

Automated: 86 tests.

# Version 1.1.0

Automated: 82 tests (`python -m unittest discover -s tests`), covering validation, search, cancel, reconnect, restore, recovery, VPN Gate parsing and the window's connection flow.

Live, with an in-memory stand-in for the Windows proxy: server search against the real public lists, and the VPN Gate list (98 of 98 configurations passed validation when checked). Public server availability changes constantly.

Live on Windows with the real proxy (19 December 2026): connect, changed exit IP, health check, switch to another server, disconnect, and exact restoration of the previous settings. After a simulated crash while connected, the packaged `--restore-proxy` command restored them exactly. The installer upgraded 1.0.0 to 1.1.0 and the installed app started.

Unexplained stall: after heavy search testing at 48 servers at a time, new connections from many programs on the test PC timed out, and still did after a restart. The cause is unknown. It cleared around the time the Portmaster firewall was paused, but its log shows it kept checking connections throughout, including the successful tests above. The search now tests 24 servers at a time.

Not tested in 1.1.0: real OpenVPN/WireGuard tunnels, the administrator restart, and automatic restore after a Windows restart.

The record below is for version 1.0.

# Verification record

Tested on Windows with Python 3.14, PyQt6 6.11.0 / Qt 6.11.2, and requests 2.34.2.

`python -m unittest discover -s tests -v`: **37 tests passed**.

Coverage includes blocked configuration hooks, inline OpenVPN parsing, local-model selection, invalid model responses, metadata-only prompts, Windows profile-store round trip and ACL setup, startup with a simulated local model, empty-model guidance, all four dashboard states, Latin font availability, country flag rendering, ICO decoding at seven sizes, stale/zero WireGuard handshakes, and OpenVPN reconnection state detection.

The GUI tests use Qt offscreen rendering. `dashboard.png` was visually inspected after fixing a Qt virtual-method name collision and explicitly registering the Windows system font for offscreen rendering. `aurora/assets/aurora.png` was also visually inspected. ICO entries were individually decoded and checked for size and transparent corners.

Packaging follow-up: PyInstaller 6.22.3 and Inno Setup 6 produce the standalone Windows client and per-user installer. A real local DeepSeek routing test exposed token exhaustion from separate thinking output. A diagnostic request with `think: false` returned the required schema. Regression tests now check the request setting and actionable guidance for incomplete responses.

The first installed build failed to import QtCore. Analysis showed the packager had collected Poppler's ICU library from the host PATH; it lacked all 20 ICU exports required by Qt. The build now isolates PATH to Python, Qt, and Windows, and `tools/verify_bundle.py` rejects unrelated host libraries, copied Windows CRT/API DLLs, and missing ICU exports. The installer removes the specific obsolete runtime DLLs when upgrading the earlier build.

Installed-app testing also exposed a model-discovery timeout: the local Ollama library contains 34 models and API logs showed requests taking around 3Ã¢â‚¬â€œ4 seconds. The former four-second timeout canceled otherwise healthy requests. Discovery now uses a three-second connection timeout and twenty-second read timeout on a background worker. A regression test enforces a bounded read allowance for slow local libraries. The packaged `--diagnose <report.json>` command captures read-only model discovery and Qt import results for repeatable installed-binary verification.

Further checks cover the fixed-size/non-maximizable window, actionable Connect behavior, recognizing an installed Ollama without offering reinstallation, public proxy input filtering, exact Windows proxy restoration, failed-verification rollback, crash recovery, and preservation of user changes. Registry-changing tests use an isolated in-memory registry; they do not change the computer's proxy settings.

Live community discovery returned 150 US HTTP proxy candidates. A bounded sample of 60 yielded three certificate-verified HTTPS responses with exit IPs different from the direct connection; the fastest measured probe was 1116 ms. This is a point-in-time availability check, not a guarantee that those proxies will remain available. The Windows-native response decoder accepts either JSON or plain IP responses and rejects private addresses and malformed content. Additional tests verify partial-write rollback and free-mode Connect dispatch without imported profiles.

The native WinINet HTTPS verification transport was exercised successfully without changing Windows proxy settings. Recovery snapshots are flushed to disk and atomically replaced before changing proxy settings. The application requires explicit consent before global proxy activation; unit tests use the isolated backend. A separate controlled live integration test reproduced the reported activation failure: HTTPS proxy probes succeeded while WinINet still used the direct route. The fix uses INTERNET_OPTION_PER_CONNECTION_OPTION to update effective LAN settings, snapshots those settings in the recovery journal, and restores them alongside the registry values. A new regression test checks effective-option activation and exact restoration.

Not exercised by unit tests: downloading/running Ollama's installer, privileged VPN startup, provider authentication, live traffic routing, or DNS/IPv6 behavior. These require external software, credentials, and/or intentional system network changes. Tests do not establish a privacy or security audit.

To repeat:

```powershell
.\.venv\Scripts\python.exe tools/build_icon.py
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m compileall -q aurora tools tests launcher.py
```

Post-fix live integration test: the full FreeProxy controller used the running local DeepSeek model, selected a community proxy, verified a Windows exit IP different from the direct route and matching the HTTPS probe, passed the health check, and disconnected. Effective connection options and previous registry settings were restored exactly. See `proxy-connection-verification.json`; no user IPs are recorded. Public proxies failed transiently during retries before a working route was found.

The rebuilt installer completed successfully. The installed executable passed read-only diagnostics (Qt imported, 34 local Ollama models discovered), and its live dashboard was inspected in the ready/disconnected state.

Health-timeout follow-up: a single WinINet timeout previously caused immediate disconnect and exposed an untranslated Windows error. Health checks now retry transient network failures against a second independent HTTPS IP service over the actual Windows route. Direct-IP exposure, changed settings, and TLS errors are not treated as transient successes. Regression tests cover fallback success, bounded repeated failure with an actionable message, and immediate rejection of a direct route or changed settings.

A live integration run passed three additional health checks ten seconds apart. An injected first-service timeout then exercised a real HTTPS request through the same Windows proxy to the fallback service; that check also passed. Previous Windows settings were restored exactly afterward. See `proxy-health-verification.json`. This point-in-time check cannot guarantee ongoing availability of volunteer public proxies.

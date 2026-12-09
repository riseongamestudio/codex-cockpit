# Codex Cockpit for Android

A small native Android shell for your self-hosted Codex Cockpit. The normal app screen has no browser address bar or tabs. It uses Android System WebView and the same desktop/mobile interface as the PC server.

## Connect

1. Run Codex Cockpit on your PC. When away from home, connect the PC and phone to the same Tailscale network.
2. Open the Android app on the same Wi-Fi. It searches for Cockpit PCs for up to eight seconds; choose your PC and tap Connect. You can also enter a server URL such as `https://your-pc.your-tailnet.ts.net`.
3. Request pairing in Cockpit and approve the phone on the PC once. The WebView keeps its authentication cookie. Later launches reopen the saved PC automatically.

After pairing, the app learns that PC's LAN and Tailscale addresses from its authenticated connection information. It prefers LAN on Wi-Fi and tries saved Tailscale addresses when away. Moving between these addresses does not require a new pairing code. If the LAN address changes, discovery can locate a candidate again, but the candidate must prove the paired PC's identity before receiving the authentication cookie.

Discovery works on the local network. Tailscale does not forward LAN mDNS discovery; a first-ever remote connection needs a known server address. Pairing once over LAN saves the advertised Tailscale address for later remote use.

Long-press the launcher icon and choose **Máy chủ** to change the server. The PC and server must remain running. This is a companion app, not a standalone Codex agent, cloud relay, or background push notification service.

Optional setup link for a future QR flow:

```text
codexcockpit://connect?url=https%3A%2F%2Fyour-pc.your-tailnet.ts.net
```

Opening that link pre-fills setup; the user still taps Connect. One-time query/fragment values are not saved as the server address. The web interface can link to `codexcockpit://settings` to open native server setup after a user tap.

## Build

Requirements: JDK 17 or newer, Android SDK platform 36 and Build Tools 35.0.0. No third-party Android runtime libraries are used.

Set `ANDROID_HOME` to the SDK directory or create ignored `local.properties` with `sdk.dir=...`, then run:

```powershell
.\gradlew.bat --no-daemon :app:assembleDebug :app:lintDebug
```

Outputs: `app/build/outputs/apk/debug/app-debug.apk` and `app/build/reports/lint-results-debug.html`.

Release signing is optional for source builds. Put the following in an **untracked private file outside the repository** and set `COCKPIT_SIGNING_PROPERTIES` to its absolute path:

```properties
storeFile=C:/private/cockpit-release.jks
storePassword=your-private-password
keyAlias=cockpit
keyPassword=your-private-password
```

Then build `:app:assembleRelease`. Reuse the same private key for updates. Without signing properties, the release output is unsigned. Never publish the keystore or signing properties.

## Connection policy

- Only explicit HTTP/HTTPS server URLs are accepted; embedded credentials are rejected.
- Discovery announcements do not establish trust. The PC's persistent installation ID and private connection proof key establish which saved addresses belong to the paired PC.
- Before transmitting the fixed Cockpit authentication cookie to an alias, the app verifies a fresh HMAC challenge bound to the installation ID and exact origin. Other cookies are never copied. Authentication cookies remain HttpOnly and SameSite=Strict; HTTPS aliases also use Secure.
- Alias probes run off the UI thread with a two-second deadline per candidate, bounded saved addresses, no redirects, and no background discovery. The proof guards against stale addresses and impersonated discovery IDs; HTTPS/Tailscale still supplies transport protection.
- Top-level navigation stays inside the configured origin. User-tapped external HTTP/HTTPS links open an installed browser.
- Invalid TLS certificates are blocked; there is no bypass button.
- Cleartext HTTP is allowed for a user-configured local/Tailscale address. Prefer HTTPS through Tailscale Serve.
- No JavaScript-to-native command bridge, file/content URL access, camera, microphone, or location permission is exposed. Cookies are first-party only; app backup is disabled.
- The app pauses WebView work when backgrounded. It does not hold a wake lock or run a background polling service.

Android 8.0+ (API 26) is supported. The app targets API 35. Runtime checks on a real device remain separate from successful compilation and lint.

Run the platform-independent URL validation checks with `./verification/check.ps1` (PowerShell + JDK).

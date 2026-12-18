# Compta.ma — Desktop Application (Tauri 2.x)

Compta.ma can be distributed as a native Windows desktop installer (`.exe` via NSIS, with WiX `.msi` also supported) powered by **Tauri 2.x**, wrapping the existing React SPA (`frontend/dist`) and connecting to the unmodified Django backend.

> **Web deployment unaffected**: When opened in a regular browser (`window.__TAURI__` is absent), the frontend skips the desktop gate and keeps using relative `/api/...` same-origin requests identically to before.

---

## 1. Deployment Modes & First-Run Setup Wizard

On first launch inside the Tauri webview (detected via `window.__TAURI__`), if no configuration file exists yet, `DesktopGate` displays the **Configuration initiale** wizard (`frontend/src/pages/DesktopSetup.tsx`) asking the user to pick one of three modes:

1. **Serveur réseau local (LAN)** — Connects to an existing Django server inside the office network (e.g. `http://192.168.1.50:8000`). No internet required. Accepts `http://` or `https://` (bare `host:port` defaults to `http://`).
2. **Cloud hébergé** — Connects to a remote managed HTTPS server (e.g. `https://app.compta.ma`). Requires internet and enforces `https://` (plain `http://` is rejected).
3. **Autonome (Standalone)** — Runs the bundled Django backend + SQLite locally on the same machine as a Tauri sidecar process. No separate server, no internet, no Docker.

### Validation, persistence, and error handling
- **Reachability check**: For LAN and Cloud modes, the wizard runs `GET <serverUrl>/health/` (expecting HTTP `200` and `{"status": "ok"}`) before persisting.
- **Persistent storage**: The chosen mode and server URL are saved atomically to `connection.json` inside Tauri's `app_config_dir()` (NOT `localStorage`), so settings survive app upgrades and reinstalls:
  - Windows: `%APPDATA%\ma.comptapro.desktop\connection.json`
  - macOS: `~/Library/Application Support/ma.comptapro.desktop/connection.json`
  - Linux: `~/.config/ma.comptapro.desktop/connection.json`
- **Networking**: On startup, `DesktopGate` sets the configurable base URL in `frontend/src/api.ts` via `setApiBase(url)` (defaulting to `""` on web). Inside Tauri, requests route through the Rust HTTP bridge (`desktop/src-tauri/src/http_bridge.rs`) backed by `reqwest` with a persistent cookie store, ensuring Django session + CSRF cookies work cleanly across Standalone HTTP, LAN HTTP, and Cloud HTTPS without CORS issues or backend changes.
- **Startup error screens**:
  - **LAN / Cloud unreachable**: Displays **"Serveur injoignable"** with the configured address, the actual network/HTTP error, a **Réessayer** button, and a **Modifier les paramètres de connexion** button.
  - **Standalone sidecar failure**: Displays **"Impossible de démarrer le serveur local"** with the actual exit code and captured stdout/stderr log, plus **Réessayer** and **Modifier les paramètres de connexion**.
- **Changing settings later**:
  - From the sidebar: **Paramètres → Connexion serveur** (`/parametres/connexion`, visible only inside Tauri).
  - From the login screen (even before signing in): **Modifier les paramètres de connexion** link at the bottom of the login card.

> **Direct export/download links note**: JSON API calls, file uploads (`uploadFile`/`uploadFiles`), and POST downloads (`downloadPost`) automatically use the configured `apiBase` + Tauri HTTP bridge. Traditional `<a href="/api/...">` report/PDF links inside existing pages were intentionally left untouched in this initial shell to avoid modifying existing page components; a follow-up pass can route those through `apiUrl()` or a Tauri download handler if needed.

---

## 2. Standalone Mode: Sidecar Packaging & Disk Layout

### Packaging (`desktop/sidecar/`)
- **Bundler**: **PyInstaller** (`--onefile`, `desktop/sidecar/compta_backend.spec`), chosen because it is mature on Windows, bundles the Python runtime + Django + all app migrations + data files (`ledger/data/*`, `statements/data/*`) into a single self-contained `.exe`, and integrates directly with Tauri 2's `externalBin` sidecar mechanism.
- **Entrypoint**: `desktop/sidecar/run_backend.py`:
  - Binds to `127.0.0.1` on an ephemeral local port picked dynamically by Rust (`TcpListener::bind("127.0.0.1:0")` in `desktop/src-tauri/src/sidecar.rs` — never hardcoded).
  - Reuses Django's existing `manage.py migrate` (`call_command("migrate", interactive=False)`) automatically on startup if the SQLite DB does not exist yet or is behind on migrations.
  - Serves `config.wsgi.application` via a multi-threaded stdlib WSGI server (`ThreadingMixIn` + `WSGIServer`), avoiding extra runtime dependencies.
  - Exits cleanly when Tauri exits (`RunEvent::Exit` / `RunEvent::ExitRequested`) AND watches parent stdin EOF (`--watch-stdin`) to prevent orphan processes.

### File locations on disk (Windows)
- **Installed binaries** (replaced on upgrade, read-only):
  - `%LOCALAPPDATA%\Compta.ma\` (per-user NSIS) or `C:\Program Files\Compta.ma\` (per-machine)
  - Contains `Compta.ma.exe` and the bundled sidecar `compta-backend.exe`.
- **User configuration & standalone data** (persisted across upgrades and reinstalls):
  - Config file: `%APPDATA%\ma.comptapro.desktop\connection.json`
  - SQLite database: `%APPDATA%\ma.comptapro.desktop\compta.sqlite3`
  - INEO uploaded files (`MEDIA_ROOT`): `%APPDATA%\ma.comptapro.desktop\media\`
  - Persistent Django `SECRET_KEY` (auto-generated on first run): `%APPDATA%\ma.comptapro.desktop\secret.key`

---

## 3. Building the Windows Installer Locally

### Prerequisites (Windows)
- **Python 3.11+** (tested on 3.13)
- **Node.js 20+** and **npm**
- **Rust toolchain** (`rustup`, `rustc`, `cargo` — `x86_64-pc-windows-msvc`)
- **Microsoft C++ Build Tools** (MSVC linker) & **WebView2 Runtime** (preinstalled on Windows 10/11)
- *(Tauri automatically downloads NSIS on Windows during `tauri build`.)*

### Exact build commands (from a fresh clone)

```powershell
# 1. Create a Python virtualenv and install backend + PyInstaller build dependencies
python -m venv .venv
.\.venv\Scripts\pip.exe install -r requirements.txt
.\.venv\Scripts\pip.exe install -r desktop\sidecar\requirements-build.txt

# 2. Build the standalone Django sidecar executable
#    Output: desktop/src-tauri/binaries/compta-backend-x86_64-pc-windows-msvc.exe
.\.venv\Scripts\python.exe desktop\sidecar\build_sidecar.py

# 3. Install frontend & desktop CLI dependencies and build the React SPA
cd frontend
npm ci
npm run build
cd ..\desktop
npm ci

# 4. Build the Windows NSIS (.exe) installer
#    (Also supports WiX .msi via: npx tauri build --bundles msi)
npm run build
```

The installer is generated at:
`desktop\src-tauri\target\release\bundle\nsis\Compta.ma_0.1.0_x64-setup.exe`

### Local development mode
```powershell
# Ensure the sidecar binary exists if testing Standalone mode:
.\.venv\Scripts\python.exe desktop\sidecar\build_sidecar.py

cd desktop
npm run dev
```
This launches the Vite dev server (`http://localhost:5173`) and opens the Tauri desktop window against it.

---

## 4. Auto-Updater & Signed Releases

`tauri-plugin-updater` is configured in `desktop/src-tauri/tauri.conf.json` with `bundle.createUpdaterArtifacts: true`, the embedded minisign public key (`plugins.updater.pubkey`), and the static GitHub Releases manifest endpoint:

```json
"plugins": {
  "updater": {
    "endpoints": [
      "https://github.com/BouizemHamza/compta.ma/releases/latest/download/latest.json"
    ],
    "pubkey": "<embedded minisign public key>"
  }
}
```

### Cutting a signed release (GitHub Actions)
The release workflow (`.github/workflows/desktop-release.yml`) automatically builds, signs, and publishes the Windows installer along with `latest.json` on GitHub Releases whenever a version tag is pushed:

```powershell
git tag vX.Y.Z
git push origin vX.Y.Z
```

- **Secrets management**: The signing private key and its password live **only** in GitHub Actions secrets (`TAURI_SIGNING_PRIVATE_KEY` and `TAURI_SIGNING_PRIVATE_KEY_PASSWORD`) — **never** commit any private key or secret material to the repository.
- **Key rotation** (if ever needed): generate a new keypair with `npx tauri signer generate -w $HOME\.tauri\compta-ma.key`, update `plugins.updater.pubkey` in `desktop/src-tauri/tauri.conf.json`, and update the two GitHub Actions secrets.
- **Local unsigned builds without the signing key**: Because `createUpdaterArtifacts` is `true` and `pubkey` is set, Tauri expects `TAURI_SIGNING_PRIVATE_KEY` at the end of `npx tauri build`. To build an unsigned installer locally without the private key, run:
  ```powershell
  npx tauri build --config '{"bundle":{"createUpdaterArtifacts":false}}'
  ```
- *(Optional for Windows SmartScreen)*: Configure a Windows EV/Authenticode code-signing certificate (`bundle.windows.certificateThumbprint` or Azure Trusted Signing) so Windows does not display an "Unknown publisher" prompt.

---

## 5. Verification & Tests

### Automated smoke test (standalone sidecar + fresh SQLite DB)
```powershell
# Against Python launcher directly:
.\.venv\Scripts\python.exe e2e\run_desktop_sidecar_smoke.py

# Against the compiled PyInstaller sidecar .exe:
.\.venv\Scripts\python.exe e2e\run_desktop_sidecar_smoke.py --binary desktop\src-tauri\binaries\compta-backend-x86_64-pc-windows-msvc.exe
```
Verifies: dynamic local port binding on `127.0.0.1`, fresh SQLite creation + automatic `manage.py migrate` (asserts real tables `core_user` and `ledger_entry` exist), `GET /health/` → `200 {"status": "ok"}`, `GET /api/auth/session/` → `200`, and clean process shutdown.

### Automated unit tests (wizard config read/write in all 3 modes)
- **Rust (`desktop/src-tauri`)**: `cargo test` — tests `config.rs` atomic write & read-back for `lan`, `cloud`, and `standalone` modes + missing-config handling + `sidecar.rs` dynamic port allocation.
- **Frontend (`frontend/`)**: `npm run test` (`src/lib/desktop.test.ts`) — tests URL validation/normalization for LAN & Cloud, configurable `apiUrl()`, and Tauri IPC config persistence round-trip across all 3 modes.

### Manual first-run wizard verification (all 3 modes)
1. Delete `%APPDATA%\ma.comptapro.desktop\connection.json` (if present) and launch the built `Compta.ma.exe`.
2. Verify the **Configuration initiale** wizard appears automatically.
3. **LAN mode**: Select *Serveur réseau local (LAN)*, enter an unreachable IP → confirm inline error; enter a running Django server (e.g. `http://127.0.0.1:8000`) → click *Tester et enregistrer* → confirm login screen loads and `connection.json` contains `{"mode": "lan", "serverUrl": "..."}`.
4. **Cloud mode**: Open *Modifier les paramètres de connexion*, select *Cloud hébergé*, verify `http://...` is rejected and a valid `https://...` Compta.ma URL passes `/health/` and saves `{"mode": "cloud", "serverUrl": "https://..."}`.
5. **Standalone mode**: Open *Modifier les paramètres de connexion*, select *Autonome (Standalone)* → click *Démarrer en mode autonome* → verify `%APPDATA%\ma.comptapro.desktop\compta.sqlite3` is created/migrated, the login screen loads, and closing the window stops `compta-backend.exe` cleanly (confirm in Task Manager).
6. **Unreachable server at startup**: Edit `connection.json` to `{"mode": "lan", "serverUrl": "http://127.0.0.1:1"}` and relaunch → verify the **Serveur injoignable** screen displays the address, **Réessayer**, and **Modifier les paramètres de connexion**.

---

## 6. Explicitly Out of Scope / Not Yet Implemented

- **Licensing & activation**: Not implemented in this phase. A `// TODO: licensing` marker is placed in `frontend/src/pages/DesktopSetup.tsx` right where the connection wizard finishes as the natural integration point.
- **Final branding / app icon**: `desktop/src-tauri/icons/` contains clearly flagged **PLACEHOLDER** icons (`README_PLACEHOLDER.txt`) and `ma.comptapro.desktop` is a placeholder bundle identifier; replace both before commercial release.
- **macOS & Linux packaging / notarization**: Cross-platform scaffolding is in place (`tauri.conf.json`, `build_sidecar.py`), but only the Windows target has been built and verified in this phase.
- **Initial standalone admin onboarding UI**: On a brand-new empty standalone SQLite DB, `manage.py migrate` runs automatically; creating the first local superuser/cabinet in standalone mode (e.g. an initial admin setup screen or CLI helper) will be added in a subsequent task.

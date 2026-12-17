mod config;
mod http_bridge;
mod sidecar;

use config::{DesktopConfig, DesktopPathsInfo};
use http_bridge::{DesktopHttpRequest, DesktopHttpResponse, HealthCheckResult, HttpState};
use sidecar::{SidecarStartResult, SidecarState};
use tauri::{AppHandle, Manager, RunEvent, State};

#[tauri::command]
fn load_connection_config(app: AppHandle) -> Result<Option<DesktopConfig>, String> {
    let dir = app
        .path()
        .app_config_dir()
        .map_err(|e| format!("Impossible de résoudre app_config_dir : {e}"))?;
    config::load_from_dir(&dir)
}

#[tauri::command]
fn save_connection_config(app: AppHandle, config: DesktopConfig) -> Result<(), String> {
    let dir = app
        .path()
        .app_config_dir()
        .map_err(|e| format!("Impossible de résoudre app_config_dir : {e}"))?;
    config::save_to_dir(&dir, &config)?;
    Ok(())
}

#[tauri::command]
fn get_desktop_paths(app: AppHandle) -> Result<DesktopPathsInfo, String> {
    let cfg_dir = app
        .path()
        .app_config_dir()
        .map_err(|e| format!("Impossible de résoudre app_config_dir : {e}"))?;
    let data_dir = app
        .path()
        .app_data_dir()
        .map_err(|e| format!("Impossible de résoudre app_data_dir : {e}"))?;
    let cfg_path = config::config_file_path(&cfg_dir);
    let db_path = data_dir.join("compta.sqlite3");
    Ok(DesktopPathsInfo {
        config_path: cfg_path.to_string_lossy().to_string(),
        data_dir: data_dir.to_string_lossy().to_string(),
        db_path: db_path.to_string_lossy().to_string(),
    })
}

#[tauri::command]
async fn check_server_health(
    base_url: String,
    http: State<'_, HttpState>,
) -> Result<HealthCheckResult, String> {
    Ok(http_bridge::check_health(&http.client, &base_url).await)
}

#[tauri::command]
async fn start_standalone_sidecar(
    app: AppHandle,
    sidecar_state: State<'_, SidecarState>,
    http: State<'_, HttpState>,
) -> Result<SidecarStartResult, String> {
    sidecar::start_sidecar(&app, &sidecar_state, &http.client).await
}

#[tauri::command]
fn stop_standalone_sidecar(sidecar_state: State<'_, SidecarState>) -> Result<(), String> {
    sidecar_state.stop();
    Ok(())
}

#[tauri::command]
async fn desktop_http_request(
    req: DesktopHttpRequest,
    http: State<'_, HttpState>,
) -> Result<DesktopHttpResponse, String> {
    http_bridge::execute_request(&http.client, req).await
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let http_state = HttpState::new().expect("Failed to initialize desktop HTTP client");

    let app = tauri::Builder::default()
        .plugin(tauri_plugin_shell::init())
        .plugin(tauri_plugin_store::Builder::new().build())
        // TODO: updater — replace placeholder endpoint & generate real signing keys before first release
        // (see docs/DESKTOP_APP.md for `npx tauri signer generate` instructions).
        .plugin(tauri_plugin_updater::Builder::new().build())
        .manage(http_state)
        .manage(SidecarState::default())
        .invoke_handler(tauri::generate_handler![
            load_connection_config,
            save_connection_config,
            get_desktop_paths,
            check_server_health,
            start_standalone_sidecar,
            stop_standalone_sidecar,
            desktop_http_request,
        ])
        .build(tauri::generate_context!())
        .expect("error while building Compta.ma desktop application");

    app.run(|app_handle, event| {
        if matches!(event, RunEvent::Exit | RunEvent::ExitRequested { .. }) {
            if let Some(sidecar_state) = app_handle.try_state::<SidecarState>() {
                sidecar_state.stop();
            }
        }
    });
}

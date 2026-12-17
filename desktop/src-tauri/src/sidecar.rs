use crate::http_bridge::check_health;
use reqwest::Client;
use serde::Serialize;
use std::collections::VecDeque;
use std::fs;
use std::net::TcpListener;
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};
use tauri::{AppHandle, Manager};
use tauri_plugin_shell::process::{CommandChild, CommandEvent};
use tauri_plugin_shell::ShellExt;

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct SidecarStartResult {
    pub url: String,
    pub port: u16,
    pub db_path: String,
}

struct RunningSidecar {
    child: CommandChild,
    port: u16,
    url: String,
    db_path: String,
}

#[derive(Default)]
pub struct SidecarState {
    inner: Mutex<Option<RunningSidecar>>,
}

impl SidecarState {
    pub fn stop(&self) {
        if let Ok(mut guard) = self.inner.lock() {
            if let Some(running) = guard.take() {
                let _ = running.child.kill();
            }
        }
    }
}

/// Ask the OS kernel for an available local TCP port on 127.0.0.1 (never hardcoded).
pub fn pick_free_local_port() -> Result<u16, String> {
    let listener = TcpListener::bind("127.0.0.1:0")
        .map_err(|e| format!("Impossible d'allouer un port local disponible sur 127.0.0.1 : {e}"))?;
    let port = listener
        .local_addr()
        .map_err(|e| format!("Port local introuvable : {e}"))?
        .port();
    Ok(port)
}

pub async fn start_sidecar(
    app: &AppHandle,
    state: &SidecarState,
    client: &Client,
) -> Result<SidecarStartResult, String> {
    // Reuse an already-running healthy sidecar (idempotent across retries / reloads).
    let existing = {
        let guard = state
            .inner
            .lock()
            .map_err(|_| "Verrou interne du serveur local corrompu.".to_string())?;
        guard.as_ref().map(|r| SidecarStartResult {
            url: r.url.clone(),
            port: r.port,
            db_path: r.db_path.clone(),
        })
    };
    if let Some(info) = existing {
        if check_health(client, &info.url).await.ok {
            return Ok(info);
        }
        state.stop();
    }

    let data_dir = app
        .path()
        .app_data_dir()
        .map_err(|e| format!("Impossible de résoudre le dossier app_data_dir : {e}"))?;
    fs::create_dir_all(&data_dir)
        .map_err(|e| format!("Impossible de créer {} : {e}", data_dir.display()))?;
    let db_path = data_dir.join("compta.sqlite3");

    let port = pick_free_local_port()?;
    let url = format!("http://127.0.0.1:{port}");

    let cmd = app
        .shell()
        .sidecar("compta-backend")
        .map_err(|e| {
            format!(
                "Binaire sidecar `compta-backend` introuvable ou mal configuré : {e}.\n\
                 Vérifiez que `python desktop/sidecar/build_sidecar.py` a bien été exécuté avant le build Tauri."
            )
        })?
        .args([
            "--host",
            "127.0.0.1",
            "--port",
            &port.to_string(),
            "--data-dir",
            &data_dir.to_string_lossy(),
            "--watch-stdin",
        ]);

    let (mut rx, child) = cmd
        .spawn()
        .map_err(|e| format!("Échec du lancement du serveur local `compta-backend` : {e}"))?;

    let logs: Arc<Mutex<VecDeque<String>>> = Arc::new(Mutex::new(VecDeque::with_capacity(64)));
    let exited: Arc<Mutex<Option<String>>> = Arc::new(Mutex::new(None));

    let logs_bg = Arc::clone(&logs);
    let exited_bg = Arc::clone(&exited);
    tauri::async_runtime::spawn(async move {
        while let Some(ev) = rx.recv().await {
            match ev {
                CommandEvent::Stdout(line) | CommandEvent::Stderr(line) => {
                    let txt = String::from_utf8_lossy(&line).trim_end().to_string();
                    if !txt.is_empty() {
                        if let Ok(mut buf) = logs_bg.lock() {
                            if buf.len() >= 50 {
                                buf.pop_front();
                            }
                            buf.push_back(txt);
                        }
                    }
                }
                CommandEvent::Error(err) => {
                    if let Ok(mut ex) = exited_bg.lock() {
                        *ex = Some(format!("Erreur processus : {err}"));
                    }
                    break;
                }
                CommandEvent::Terminated(payload) => {
                    if let Ok(mut ex) = exited_bg.lock() {
                        *ex = Some(format!(
                            "Processus arrêté prématurément (code={:?}, signal={:?})",
                            payload.code, payload.signal
                        ));
                    }
                    break;
                }
                _ => {}
            }
        }
    });

    {
        let mut guard = state
            .inner
            .lock()
            .map_err(|_| "Verrou interne du serveur local corrompu.".to_string())?;
        *guard = Some(RunningSidecar {
            child,
            port,
            url: url.clone(),
            db_path: db_path.to_string_lossy().to_string(),
        });
    }

    // Poll `/health/` up to 45s (first launch runs `manage.py migrate` on SQLite).
    let deadline = Instant::now() + Duration::from_secs(45);
    loop {
        if let Ok(ex) = exited.lock() {
            if let Some(reason) = ex.as_ref() {
                state.stop();
                let tail = logs
                    .lock()
                    .map(|b| b.iter().cloned().collect::<Vec<_>>().join("\n"))
                    .unwrap_or_default();
                return Err(format!("{reason}\n\nJournal du serveur local :\n{tail}"));
            }
        }

        if check_health(client, &url).await.ok {
            return Ok(SidecarStartResult {
                url,
                port,
                db_path: db_path.to_string_lossy().to_string(),
            });
        }

        if Instant::now() >= deadline {
            state.stop();
            let tail = logs
                .lock()
                .map(|b| b.iter().cloned().collect::<Vec<_>>().join("\n"))
                .unwrap_or_default();
            return Err(format!(
                "Délai dépassé (45 s) en attendant {url}/health/.\n\nJournal du serveur local :\n{tail}"
            ));
        }

        tokio::time::sleep(Duration::from_millis(250)).await;
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn picks_valid_ephemeral_port() {
        let p = pick_free_local_port().unwrap();
        assert!(p >= 1024);
    }
}

use serde::{Deserialize, Serialize};
use std::fs;
use std::path::{Path, PathBuf};

pub const CONFIG_FILENAME: &str = "connection.json";

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "lowercase")]
pub enum ConnectionMode {
    Lan,
    Cloud,
    Standalone,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct DesktopConfig {
    pub mode: ConnectionMode,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub server_url: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct DesktopPathsInfo {
    pub config_path: String,
    pub data_dir: String,
    pub db_path: String,
}

pub fn config_file_path(config_dir: &Path) -> PathBuf {
    config_dir.join(CONFIG_FILENAME)
}

pub fn load_from_dir(config_dir: &Path) -> Result<Option<DesktopConfig>, String> {
    let path = config_file_path(config_dir);
    if !path.exists() {
        return Ok(None);
    }
    let raw = fs::read_to_string(&path)
        .map_err(|e| format!("Lecture impossible de {} : {e}", path.display()))?;
    let cfg: DesktopConfig = serde_json::from_str(&raw)
        .map_err(|e| format!("Fichier de configuration invalide ({}) : {e}", path.display()))?;
    Ok(Some(cfg))
}

pub fn save_to_dir(config_dir: &Path, config: &DesktopConfig) -> Result<PathBuf, String> {
    fs::create_dir_all(config_dir)
        .map_err(|e| format!("Impossible de créer {} : {e}", config_dir.display()))?;
    let path = config_file_path(config_dir);
    let tmp = config_dir.join(format!("{CONFIG_FILENAME}.tmp"));
    let json = serde_json::to_string_pretty(config)
        .map_err(|e| format!("Sérialisation impossible : {e}"))?;
    fs::write(&tmp, json)
        .map_err(|e| format!("Écriture impossible dans {} : {e}", tmp.display()))?;
    fs::rename(&tmp, &path)
        .map_err(|e| format!("Impossible d'enregistrer {} : {e}", path.display()))?;
    Ok(path)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::time::{SystemTime, UNIX_EPOCH};

    fn temp_dir(tag: &str) -> PathBuf {
        let nanos = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap()
            .as_nanos();
        let dir = std::env::temp_dir().join(format!("compta_ma_cfg_test_{tag}_{nanos}"));
        fs::create_dir_all(&dir).unwrap();
        dir
    }

    #[test]
    fn missing_config_returns_none() {
        let dir = temp_dir("missing");
        let loaded = load_from_dir(&dir).unwrap();
        assert_eq!(loaded, None);
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn round_trip_all_three_modes() {
        let dir = temp_dir("modes");
        let cases = vec![
            DesktopConfig {
                mode: ConnectionMode::Lan,
                server_url: Some("http://192.168.1.50:8000".into()),
            },
            DesktopConfig {
                mode: ConnectionMode::Cloud,
                server_url: Some("https://app.compta.ma".into()),
            },
            DesktopConfig {
                mode: ConnectionMode::Standalone,
                server_url: None,
            },
        ];

        for cfg in cases {
            save_to_dir(&dir, &cfg).unwrap();
            let loaded = load_from_dir(&dir).unwrap();
            assert_eq!(loaded, Some(cfg));
        }
        let _ = fs::remove_dir_all(&dir);
    }
}

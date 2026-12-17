use base64::engine::general_purpose::STANDARD as B64;
use base64::Engine;
use reqwest::header::{HeaderMap, HeaderName, HeaderValue, REFERER};
use reqwest::multipart::{Form, Part};
use reqwest::{Client, Method, Url};
use serde::{Deserialize, Serialize};
use std::collections::HashMap;
use std::time::Duration;

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct HealthCheckResult {
    pub ok: bool,
    pub status: Option<u16>,
    pub error: Option<String>,
}

#[derive(Debug, Clone, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct DesktopHttpPart {
    pub name: String,
    pub filename: Option<String>,
    pub content_type: Option<String>,
    pub data_base64: Option<String>,
    pub text: Option<String>,
}

#[derive(Debug, Clone, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct DesktopHttpRequest {
    pub url: String,
    pub method: String,
    pub headers: HashMap<String, String>,
    pub json_body: Option<String>,
    pub parts: Option<Vec<DesktopHttpPart>>,
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct DesktopHttpResponse {
    pub status: u16,
    pub headers: HashMap<String, String>,
    pub body_base64: String,
}

pub struct HttpState {
    pub client: Client,
}

impl HttpState {
    pub fn new() -> Result<Self, String> {
        let client = Client::builder()
            .cookie_store(true)
            .connect_timeout(Duration::from_secs(10))
            .timeout(Duration::from_secs(120))
            .build()
            .map_err(|e| format!("Initialisation HTTP impossible : {e}"))?;
        Ok(Self { client })
    }
}

pub async fn check_health(client: &Client, base_url: &str) -> HealthCheckResult {
    let url = format!("{}/health/", base_url.trim_end_matches('/'));
    let resp = match client.get(&url).timeout(Duration::from_secs(8)).send().await {
        Ok(r) => r,
        Err(e) => {
            return HealthCheckResult {
                ok: false,
                status: None,
                error: Some(format!("Erreur réseau : {e}")),
            };
        }
    };

    let status = resp.status().as_u16();
    if status != 200 {
        return HealthCheckResult {
            ok: false,
            status: Some(status),
            error: Some(format!("Le serveur a répondu HTTP {status} sur /health/.")),
        };
    }

    match resp.json::<serde_json::Value>().await {
        Ok(v) if v.get("status").and_then(|s| s.as_str()) == Some("ok") => HealthCheckResult {
            ok: true,
            status: Some(200),
            error: None,
        },
        Ok(_) => HealthCheckResult {
            ok: false,
            status: Some(200),
            error: Some("Réponse /health/ inattendue (ce serveur ne semble pas être Compta.ma).".into()),
        },
        Err(e) => HealthCheckResult {
            ok: false,
            status: Some(200),
            error: Some(format!("Réponse /health/ non JSON : {e}")),
        },
    }
}

pub async fn execute_request(
    client: &Client,
    req: DesktopHttpRequest,
) -> Result<DesktopHttpResponse, String> {
    let method = Method::from_bytes(req.method.as_bytes())
        .map_err(|e| format!("Méthode HTTP invalide : {e}"))?;
    let parsed_url = Url::parse(&req.url).map_err(|e| format!("URL invalide : {e}"))?;

    let mut header_map = HeaderMap::new();
    for (k, v) in &req.headers {
        if let (Ok(name), Ok(val)) = (
            HeaderName::from_bytes(k.as_bytes()),
            HeaderValue::from_str(v),
        ) {
            header_map.insert(name, val);
        }
    }

    // Django's CsrfViewMiddleware checks Referer on HTTPS requests.
    if let Ok(origin) = HeaderValue::from_str(&format!("{}/", parsed_url.origin().ascii_serialization())) {
        header_map.entry(REFERER).or_insert(origin);
    }

    let mut builder = client.request(method, parsed_url).headers(header_map);

    if let Some(parts) = req.parts {
        let mut form = Form::new();
        for p in parts {
            if let Some(b64) = p.data_base64 {
                let raw = B64
                    .decode(b64)
                    .map_err(|e| format!("Décodage pièce jointe impossible : {e}"))?;
                let mut part = Part::bytes(raw);
                if let Some(fname) = p.filename {
                    part = part.file_name(fname);
                }
                if let Some(ct) = p.content_type {
                    if let Ok(typed) = part.mime_str(&ct) {
                        part = typed;
                    } else {
                        part = Part::bytes(Vec::new());
                    }
                }
                form = form.part(p.name, part);
            } else if let Some(txt) = p.text {
                form = form.text(p.name, txt);
            }
        }
        builder = builder.multipart(form);
    } else if let Some(body) = req.json_body {
        builder = builder.body(body);
    }

    let resp = builder
        .send()
        .await
        .map_err(|e| format!("Serveur injoignable : {e}"))?;

    let status = resp.status().as_u16();
    let mut out_headers = HashMap::new();
    for (k, v) in resp.headers() {
        if let Ok(val) = v.to_str() {
            out_headers.insert(k.as_str().to_lowercase(), val.to_string());
        }
    }
    let bytes = resp
        .bytes()
        .await
        .map_err(|e| format!("Lecture réponse HTTP impossible : {e}"))?;

    Ok(DesktopHttpResponse {
        status,
        headers: out_headers,
        body_base64: B64.encode(bytes),
    })
}

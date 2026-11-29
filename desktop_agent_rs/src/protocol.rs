use serde::{Deserialize, Serialize};
use serde_json::Value;

pub const PROTOCOL_VERSION: u32 = 1;

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ClientInfo {
    #[serde(default)]
    pub kind: Option<String>,
    #[serde(default)]
    pub pid: Option<u32>,
    #[serde(default)]
    pub session_id: Option<String>,
    #[serde(default)]
    pub device_id: Option<String>,
    #[serde(default)]
    pub user_id: Option<i64>,
}

#[derive(Debug, Clone, Serialize, Deserialize, Default)]
pub struct AuthInfo {
    #[serde(default)]
    pub mode: Option<String>,
    #[serde(default)]
    pub token: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize, Default)]
pub struct RequestContext {
    #[serde(default)]
    pub conversation_id: Option<i64>,
    #[serde(default)]
    pub plan_id: Option<String>,
    #[serde(default)]
    pub step_id: Option<String>,
    #[serde(default)]
    pub approval_token: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct RequestConstraints {
    #[serde(default = "default_timeout_ms")]
    pub timeout_ms: u64,
    #[serde(default)]
    pub dry_run: bool,
    #[serde(default)]
    pub allow_undo: bool,
}

fn default_timeout_ms() -> u64 { 15_000 }

impl Default for RequestConstraints {
    fn default() -> Self {
        Self { timeout_ms: default_timeout_ms(), dry_run: false, allow_undo: false }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct BrokerRequest {
    #[serde(default = "default_v")]
    pub v: u32,
    #[serde(default)]
    pub request_id: Option<String>,
    #[serde(default)]
    pub ts: Option<String>,
    #[serde(default)]
    pub client: Option<ClientInfo>,
    #[serde(default)]
    pub auth: Option<AuthInfo>,
    #[serde(default)]
    pub capability: Option<String>,
    // legacy compat
    #[serde(default)]
    pub cmd: Option<String>,
    #[serde(default)]
    pub args: Value,
    #[serde(default)]
    pub context: Option<RequestContext>,
    #[serde(default)]
    pub constraints: Option<RequestConstraints>,
    #[serde(default)]
    pub id: Option<String>, // legacy
}

fn default_v() -> u32 { 1 }

impl BrokerRequest {
    pub fn capability_name(&self) -> &str {
        self.capability
            .as_deref()
            .or(self.cmd.as_deref())
            .unwrap_or("")
    }
    pub fn request_id(&self) -> Option<String> {
        self.request_id.clone().or(self.id.clone())
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct AuditMeta {
    pub ts: String,
    pub duration_ms: u64,
    pub policy_decision: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub risk: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub approval_id: Option<String>,
    pub executor: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub target_fingerprint: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub plan_id: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub step_id: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct BrokerError {
    pub code: String,
    pub message: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub details: Option<Value>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct BrokerResponse {
    pub v: u32,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub request_id: Option<String>,
    pub ok: bool,
    pub capability: String,
    pub status: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub result: Option<Value>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub warnings: Vec<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub error: Option<BrokerError>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub audit: Option<AuditMeta>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub undo: Option<Value>,
    // legacy compat fields
    #[serde(skip_serializing_if = "Option::is_none")]
    pub id: Option<String>,
}

impl BrokerResponse {
    pub fn ok(request_id: Option<String>, capability: &str, result: Value, audit: AuditMeta) -> Self {
        Self {
            v: PROTOCOL_VERSION,
            id: request_id.clone(),
            request_id,
            ok: true,
            capability: capability.to_string(),
            status: "ok".to_string(),
            result: Some(result),
            warnings: vec![],
            error: None,
            audit: Some(audit),
            undo: None,
        }
    }
    pub fn err(request_id: Option<String>, capability: &str, status: &str, code: &str, message: impl Into<String>, audit: Option<AuditMeta>) -> Self {
        Self {
            v: PROTOCOL_VERSION,
            id: request_id.clone(),
            request_id,
            ok: false,
            capability: capability.to_string(),
            status: status.to_string(),
            result: None,
            warnings: vec![],
            error: Some(BrokerError { code: code.to_string(), message: message.into(), details: None }),
            audit,
            undo: None,
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct BrokerInfo {
    pub name: String,
    pub version: String,
    pub protocol_version: u32,
    pub capabilities: Vec<String>,
    pub auth_modes: Vec<String>,
    pub pid: u32,
}

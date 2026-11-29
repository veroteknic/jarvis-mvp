pub mod windows_fs;
pub mod windows_app;
pub mod windows_desktop;

use crate::protocol::{AuditMeta, BrokerRequest, BrokerResponse, BrokerInfo, PROTOCOL_VERSION};
use crate::policy;
use serde_json::json;
use std::time::Instant;

pub fn info() -> BrokerInfo {
    BrokerInfo {
        name: "carla-desktop-broker".to_string(),
        version: env!("CARGO_PKG_VERSION").to_string(),
        protocol_version: PROTOCOL_VERSION,
        capabilities: vec![
            "broker.info".into(), "ping".into(),
            "desktop.snapshot".into(), "window.list".into(),
            "fs.list".into(), "fs.inspect".into(),
            "app.launch".into(), "open_url".into(), "open_path".into(),
            "window.focus".into(), "system.info".into(),
        ],
        auth_modes: vec!["local_pipe_token".into()],
        pid: std::process::id(),
    }
}

fn now_iso() -> String {
    // basic UTC ISO-like timestamp without extra deps
    let secs = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap_or_default().as_secs();
    format!("{}Z", secs)
}

fn audit(_capability: &str, decision: &str, risk: &str, ms: u64, req: &BrokerRequest) -> AuditMeta {
    AuditMeta {
        ts: now_iso(),
        duration_ms: ms,
        policy_decision: decision.to_string(),
        risk: Some(risk.to_string()),
        approval_id: None,
        executor: "rust-broker".to_string(),
        target_fingerprint: None,
        plan_id: req.context.as_ref().and_then(|c| c.plan_id.clone()),
        step_id: req.context.as_ref().and_then(|c| c.step_id.clone()),
    }
}

pub fn handle(req: BrokerRequest) -> BrokerResponse {
    let start = Instant::now();
    let req_id = req.request_id();
    let cap = req.capability_name().to_string();
    let cap_ref: &str = &cap;
    if cap_ref.is_empty() {
        return BrokerResponse::err(req_id, "", "error", "INVALID_REQUEST", "missing capability/cmd", None);
    }

    let pol = policy::evaluate(cap_ref, &req.args);
    if !pol.allowed {
        let ms = start.elapsed().as_millis() as u64;
        return BrokerResponse::err(req_id, cap_ref, "denied", pol.code, pol.message, Some(audit(cap_ref, pol.decision, pol.risk, ms, &req)));
    }

    let result = match cap_ref {
        "broker.info" => Ok(json!(info())),
        "ping" => Ok(json!({"pong": true, "version": env!("CARGO_PKG_VERSION"), "protocol_version": PROTOCOL_VERSION})),
        "desktop.snapshot" => windows_desktop::snapshot(&req.args),
        "window.list" => windows_desktop::list_windows(&req.args),
        "fs.list" => windows_fs::list_dir(&req.args),
        "fs.inspect" => windows_fs::inspect_path(&req.args),
        "app.launch" | "launch_app" => windows_app::launch_app(&req.args),
        "open_url" | "app.open_url" => windows_app::open_url(&req.args),
        "open_path" | "app.open_path" => windows_app::open_path(&req.args),
        "window.focus" => windows_desktop::focus_window(&req.args),
        "system.info" => windows_desktop::system_info(&req.args),
        _ => Err((String::from("UNSUPPORTED_CAPABILITY"), format!("Unknown capability: {}", cap_ref))),
    };

    let ms = start.elapsed().as_millis() as u64;
    match result {
        Ok(v) => BrokerResponse::ok(req_id, cap_ref, v, audit(cap_ref, pol.decision, pol.risk, ms, &req)),
        Err((code, msg)) => BrokerResponse::err(req_id, cap_ref, "error", &code, msg, Some(audit(cap_ref, pol.decision, pol.risk, ms, &req))),
    }
}

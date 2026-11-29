use serde_json::Value;

#[derive(Debug, Clone)]
pub struct PolicyDecision {
    pub allowed: bool,
    pub decision: &'static str,
    pub risk: &'static str,
    pub code: &'static str,
    pub message: String,
}

impl PolicyDecision {
    pub fn allow(decision: &'static str, risk: &'static str) -> Self {
        Self { allowed: true, decision, risk, code: "OK", message: String::new() }
    }
    pub fn deny(code: &'static str, message: impl Into<String>, risk: &'static str) -> Self {
        Self { allowed: false, decision: "deny", risk, code, message: message.into() }
    }
}

fn str_arg(args: &Value, key: &str) -> Option<String> {
    args.get(key).and_then(|v| v.as_str()).map(|s| s.trim().to_string()).filter(|s| !s.is_empty())
}

pub fn evaluate(capability: &str, args: &Value) -> PolicyDecision {
    match capability {
        "broker.info" | "ping" | "desktop.snapshot" | "window.list" | "process.list" | "fs.list" | "fs.inspect" | "fs.search" | "system.info" => {
            PolicyDecision::allow("allow", "low")
        }
        "app.launch" => {
            if str_arg(args, "app_name").is_none() {
                return PolicyDecision::deny("INVALID_REQUEST", "app_name required", "low");
            }
            PolicyDecision::allow("allow_with_caution", "medium")
        }
        "open_url" | "app.open_url" => {
            let url = str_arg(args, "url").unwrap_or_default().to_lowercase();
            if !(url.starts_with("http://") || url.starts_with("https://")) {
                return PolicyDecision::deny("POLICY_DENIED", "only http/https URLs allowed", "medium");
            }
            PolicyDecision::allow("allow_with_caution", "medium")
        }
        "open_path" | "app.open_path" => {
            if str_arg(args, "path").is_none() {
                return PolicyDecision::deny("INVALID_REQUEST", "path required", "low");
            }
            PolicyDecision::allow("allow_with_caution", "medium")
        }
        "window.focus" => {
            if str_arg(args, "title").is_none() && args.get("pid").and_then(|v| v.as_i64()).is_none() {
                return PolicyDecision::deny("INVALID_REQUEST", "title or pid required", "low");
            }
            PolicyDecision::allow("allow", "low")
        }
        "window.close" => {
            if !args.get("confirmed").and_then(|v| v.as_bool()).unwrap_or(false) {
                return PolicyDecision::deny("APPROVAL_REQUIRED", "window.close requires confirmed=true after user approval", "medium");
            }
            PolicyDecision::allow("allow_with_approval", "medium")
        }
        "fs.write_text" => {
            let overwrite = args.get("overwrite").and_then(|v| v.as_bool()).unwrap_or(false);
            let confirmed = args.get("confirmed").and_then(|v| v.as_bool()).unwrap_or(false);
            if overwrite && !confirmed {
                return PolicyDecision::deny("APPROVAL_REQUIRED", "overwriting existing file requires confirmed=true after user approval", "medium");
            }
            PolicyDecision::allow(if confirmed { "allow_with_approval" } else { "allow_with_caution" }, "medium")
        }
        "fs.mkdir" | "fs.copy" => PolicyDecision::allow("allow_with_caution", "medium"),
        "fs.move" | "fs.rename" | "fs.delete_recycle" | "process.kill" | "system.set_volume" => {
            if !args.get("confirmed").and_then(|v| v.as_bool()).unwrap_or(false) {
                return PolicyDecision::deny("APPROVAL_REQUIRED", format!("{} requires confirmed=true after user approval", capability), "high");
            }
            PolicyDecision::allow("allow_with_approval", "high")
        }
        _ => PolicyDecision::deny("UNSUPPORTED_CAPABILITY", format!("Unknown capability: {}", capability), "low"),
    }
}

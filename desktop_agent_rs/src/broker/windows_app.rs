use serde_json::{json, Value};
use std::collections::HashMap;
use std::fs;
use std::path::{Path, PathBuf};
use std::process::Command;

fn str_arg(args: &Value, key: &str) -> Option<String> {
    args.get(key).and_then(|v| v.as_str()).map(|s| s.trim().to_string()).filter(|s| !s.is_empty())
}

fn allowed_roots() -> Vec<PathBuf> {
    let mut roots = Vec::new();
    if let Ok(home) = std::env::var("USERPROFILE").or_else(|_| std::env::var("HOME")) {
        if let Ok(p) = PathBuf::from(home).canonicalize() { roots.push(p); }
    }
    if let Ok(extra) = std::env::var("JARVIS_ALLOWED_ROOTS") {
        for part in extra.split(';') {
            let part = part.trim();
            if part.is_empty() { continue; }
            if let Ok(p) = PathBuf::from(part).canonicalize() { roots.push(p); }
        }
    }
    roots.sort(); roots.dedup(); roots
}

fn ensure_allowed_path(path: &Path) -> Result<PathBuf, (String, String)> {
    let canon = path.canonicalize().map_err(|e| ("PATH_NOT_FOUND".to_string(), format!("Invalid or missing path: {e}")))?;
    let canon_s = canon.to_string_lossy().to_lowercase();
    for root in allowed_roots() {
        let root_s = root.to_string_lossy().to_lowercase();
        if canon_s == root_s || canon_s.starts_with(&(root_s + "\\")) {
            return Ok(canon);
        }
    }
    Err(("PATH_DENIED".to_string(), format!("Path outside allowed roots: {}", canon.display())))
}

fn load_allowed_apps() -> HashMap<String, Value> {
    let mut apps: HashMap<String, Value> = HashMap::new();
    let mut insert = |k: &str, v: Value| { apps.insert(k.to_lowercase(), v); };
    insert("notepad", json!({"type":"exe","path":r"C:\Windows\System32\notepad.exe"}));
    insert("calculator", json!({"type":"exe","path":r"C:\Windows\System32\calc.exe"}));
    insert("calc", json!({"type":"exe","path":r"C:\Windows\System32\calc.exe"}));
    insert("paint", json!({"type":"exe","path":r"C:\Windows\System32\mspaint.exe"}));
    insert("explorer", json!({"type":"exe","path":r"C:\Windows\explorer.exe"}));
    insert("cmd", json!({"type":"exe","path":r"C:\Windows\System32\cmd.exe"}));
    insert("powershell", json!({"type":"exe","path":r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"}));
    insert("task manager", json!({"type":"exe","path":r"C:\Windows\System32\Taskmgr.exe"}));
    insert("settings", json!({"type":"uri","path":"ms-settings:"}));

    let local = std::env::var("LOCALAPPDATA").unwrap_or_default();
    let appdata = std::env::var("APPDATA").unwrap_or_default();
    let pf = std::env::var("ProgramFiles").unwrap_or_else(|_| r"C:\Program Files".to_string());
    let pf86 = std::env::var("ProgramFiles(x86)").unwrap_or_else(|_| r"C:\Program Files (x86)".to_string());
    let candidates: Vec<(&str, &str, PathBuf, Option<Vec<String>>)> = vec![
        ("discord", "exe_args", PathBuf::from(&local).join(r"Discord\Update.exe"), Some(vec!["--processStart".into(), "Discord.exe".into()])),
        ("spotify", "exe", PathBuf::from(&appdata).join(r"Spotify\Spotify.exe"), None),
        ("vscode", "exe", PathBuf::from(&local).join(r"Programs\Microsoft VS Code\Code.exe"), None),
        ("vscode", "exe", PathBuf::from(&pf).join(r"Microsoft VS Code\Code.exe"), None),
        ("visual studio code", "exe", PathBuf::from(&local).join(r"Programs\Microsoft VS Code\Code.exe"), None),
        ("chrome", "exe", PathBuf::from(&pf).join(r"Google\Chrome\Application\chrome.exe"), None),
        ("chrome", "exe", PathBuf::from(&pf86).join(r"Google\Chrome\Application\chrome.exe"), None),
        ("edge", "exe", PathBuf::from(&pf86).join(r"Microsoft\Edge\Application\msedge.exe"), None),
        ("edge", "exe", PathBuf::from(&pf).join(r"Microsoft\Edge\Application\msedge.exe"), None),
        ("firefox", "exe", PathBuf::from(&pf).join(r"Mozilla Firefox\firefox.exe"), None),
        ("firefox", "exe", PathBuf::from(&pf86).join(r"Mozilla Firefox\firefox.exe"), None),
    ];
    for (name, typ, p, args) in candidates {
        if !p.exists() { continue; }
        let mut v = json!({"type": typ, "path": p.to_string_lossy()});
        if let Some(a) = args { v["args"] = json!(a); }
        apps.insert(name.to_string(), v);
    }
    if let Ok(extra_path) = std::env::var("JARVIS_ALLOWED_APPS_JSON") {
        if let Ok(text) = fs::read_to_string(extra_path) {
            if let Ok(Value::Object(obj)) = serde_json::from_str::<Value>(&text) {
                for (k, v) in obj {
                    if let Some(typ) = v.get("type").and_then(|x| x.as_str()) {
                        if (typ == "exe" || typ == "uri" || typ == "exe_args") && v.get("path").and_then(|x| x.as_str()).is_some() {
                            apps.insert(k.to_lowercase(), v);
                        }
                    }
                }
            }
        }
    }
    apps
}

pub fn launch_app(args: &Value) -> Result<Value, (String, String)> {
    let raw = str_arg(args, "app_name").ok_or(("INVALID_REQUEST".to_string(), "app_name required".to_string()))?;
    if raw.chars().any(|c| matches!(c, '/' | '\\' | '&' | '|' | ';' | '$' | '`' | '<' | '>' | '(' | ')' | '[' | ']' | '{' | '}')) {
        return Err(("INVALID_REQUEST".to_string(), "Invalid app name".to_string()));
    }
    let apps = load_allowed_apps();
    let mut key = raw.to_lowercase();
    for prefix in ["open ", "launch ", "start ", "run "] {
        if key.starts_with(prefix) { key = key[prefix.len()..].trim().to_string(); }
    }
    let (name, spec) = if let Some(v) = apps.get(&key) { (key.clone(), v.clone()) } else {
        let matches: Vec<_> = apps.keys().filter(|k| k.contains(&key) || key.contains(*k)).cloned().collect();
        if matches.len() == 1 { let k = matches[0].clone(); (k.clone(), apps[&k].clone()) } else {
            return Err(("POLICY_DENIED".to_string(), format!("App not in allowlist or not found: {}", raw)));
        }
    };
    let typ = spec.get("type").and_then(|v| v.as_str()).unwrap_or("");
    let path = spec.get("path").and_then(|v| v.as_str()).unwrap_or("");
    match typ {
        "uri" => {
            let lower = path.to_lowercase();
            if !(lower.starts_with("ms-settings:") || lower.starts_with("ms-clock:") || lower.starts_with("calculator:")) {
                return Err(("POLICY_DENIED".to_string(), "Unsupported app URI scheme".to_string()));
            }
            Command::new("explorer.exe").arg(path).spawn().map_err(|e| ("EXECUTION_FAILED".to_string(), e.to_string()))?;
            Ok(json!({"ok": true, "app": name, "launched": path}))
        }
        "exe" | "exe_args" => {
            let p = PathBuf::from(path);
            if !p.exists() { return Err(("EXECUTION_FAILED".to_string(), format!("Verified app path not found: {}", p.display()))); }
            let canon = p.canonicalize().map_err(|e| ("EXECUTION_FAILED".to_string(), e.to_string()))?;
            let mut cmd = Command::new(&canon);
            if let Some(args) = spec.get("args").and_then(|v| v.as_array()) {
                for a in args { if let Some(s) = a.as_str() { cmd.arg(s); } }
            }
            cmd.spawn().map_err(|e| ("EXECUTION_FAILED".to_string(), e.to_string()))?;
            Ok(json!({"ok": true, "app": name, "launched": canon.to_string_lossy()}))
        }
        _ => Err(("POLICY_DENIED".to_string(), "Unsupported app type".to_string())),
    }
}

pub fn open_url(args: &Value) -> Result<Value, (String, String)> {
    let url = str_arg(args, "url").ok_or(("INVALID_REQUEST".to_string(), "url required".to_string()))?;
    if !(url.starts_with("http://") || url.starts_with("https://")) {
        return Err(("POLICY_DENIED".to_string(), "Only http/https URLs are allowed".to_string()));
    }
    if url.chars().any(|c| c.is_control() || c == '"' || c == '\'') {
        return Err(("INVALID_REQUEST".to_string(), "Invalid URL".to_string()));
    }
    Command::new("explorer.exe").arg(&url).spawn().map_err(|e| ("EXECUTION_FAILED".to_string(), e.to_string()))?;
    Ok(json!({"ok": true, "url": url}))
}

pub fn open_path(args: &Value) -> Result<Value, (String, String)> {
    let raw = str_arg(args, "path").ok_or(("INVALID_REQUEST".to_string(), "path required".to_string()))?;
    let p = ensure_allowed_path(Path::new(&raw))?;
    if !p.exists() { return Err(("PATH_NOT_FOUND".to_string(), format!("Path not found: {}", p.display()))); }
    Command::new("explorer.exe").arg(&p).spawn().map_err(|e| ("EXECUTION_FAILED".to_string(), e.to_string()))?;
    Ok(json!({"ok": true, "path": p.to_string_lossy()}))
}

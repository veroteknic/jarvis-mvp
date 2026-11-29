use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::collections::HashMap;
use std::ffi::OsStr;
use std::fs;
use std::io;
use std::os::windows::ffi::OsStrExt;

use std::path::{Path, PathBuf};
use std::process::Command;
use std::ptr;
use std::time::Duration;

use windows_sys::Win32::Foundation::{CloseHandle, GetLastError, INVALID_HANDLE_VALUE};
use windows_sys::Win32::Storage::FileSystem::{ReadFile, WriteFile, FILE_FLAG_FIRST_PIPE_INSTANCE, PIPE_ACCESS_DUPLEX};

use windows_sys::Win32::System::Pipes::{
    ConnectNamedPipe, CreateNamedPipeW, DisconnectNamedPipe, PIPE_READMODE_MESSAGE, PIPE_TYPE_MESSAGE,
    PIPE_UNLIMITED_INSTANCES, PIPE_WAIT,
};

const DEFAULT_PIPE: &str = r"\\.\pipe\carla-desktop-agent";
const BUF_SIZE: u32 = 64 * 1024;

#[derive(Debug, Deserialize)]
struct Request {
    #[serde(default)]
    id: Option<String>,
    cmd: String,
    #[serde(default)]
    args: Value,
    #[serde(default)]
    _confirmed: bool,
}

#[derive(Debug, Serialize)]
struct Response {
    ok: bool,
    #[serde(skip_serializing_if = "Option::is_none")]
    id: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    result: Option<Value>,
    #[serde(skip_serializing_if = "Option::is_none")]
    error: Option<String>,
}

impl Response {
    fn ok(id: Option<String>, result: Value) -> Self {
        Self { ok: true, id, result: Some(result), error: None }
    }
    fn err(id: Option<String>, error: impl Into<String>) -> Self {
        Self { ok: false, id, result: None, error: Some(error.into()) }
    }
}

fn wide(s: &str) -> Vec<u16> {
    OsStr::new(s).encode_wide().chain(std::iter::once(0)).collect()
}

fn default_allowed_roots() -> Vec<PathBuf> {
    let mut roots = Vec::new();
    if let Ok(home) = std::env::var("USERPROFILE").or_else(|_| std::env::var("HOME")) {
        if let Ok(p) = PathBuf::from(home).canonicalize() { roots.push(p); }
    }
    if let Ok(exe) = std::env::current_exe() {
        if let Some(dir) = exe.parent() {
            if let Ok(p) = dir.canonicalize() { roots.push(p); }
            if let Some(parent) = dir.parent().and_then(|p| p.parent()) {
                if let Ok(p) = parent.canonicalize() { roots.push(p); }
            }
        }
    }
    roots
}

fn allowed_roots() -> Vec<PathBuf> {
    let mut roots = default_allowed_roots();
    if let Ok(extra) = std::env::var("JARVIS_ALLOWED_ROOTS") {
        for part in extra.split(';') {
            let part = part.trim();
            if part.is_empty() { continue; }
            if let Ok(p) = PathBuf::from(part).canonicalize() { roots.push(p); }
        }
    }
    roots.sort();
    roots.dedup();
    roots
}

fn path_allowed(path: &Path) -> Result<PathBuf, String> {
    let canon = path.canonicalize().map_err(|e| format!("Invalid or missing path: {e}"))?;
    let canon_str = canon.to_string_lossy().to_lowercase();
    for root in allowed_roots() {
        let root_str = root.to_string_lossy().to_lowercase();
        if canon_str == root_str || canon_str.starts_with(&(root_str + "\\")) {
            return Ok(canon);
        }
    }
    Err(format!("Path outside allowed roots: {}", canon.display()))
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
        if apps.contains_key(name) && apps[name].get("type").and_then(|v| v.as_str()) != Some("uri") {
            // keep existing verified built-in? allow override by discovered known app path for non-builtins
        }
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

fn launch_app(app_name: &str) -> Result<Value, String> {
    let raw = app_name.trim();
    if raw.is_empty() { return Err("app_name required".to_string()); }
    if raw.chars().any(|c| matches!(c, '/' | '\\' | '&' | '|' | ';' | '$' | '`' | '<' | '>' | '(' | ')' | '[' | ']' | '{' | '}' )) {
        return Err("Invalid app name".to_string());
    }
    let apps = load_allowed_apps();
    let mut key = raw.to_lowercase();
    for prefix in ["open ", "launch ", "start ", "run "] {
        if key.starts_with(prefix) { key = key[prefix.len()..].trim().to_string(); }
    }
    let app = if let Some(v) = apps.get(&key) { (key.clone(), v.clone()) } else {
        let matches: Vec<_> = apps.keys().filter(|k| *k == &key).cloned().collect();
        if matches.len() == 1 { let k = matches[0].clone(); let v = apps[&k].clone(); (k, v) } else {
            return Err(format!("App not in allowlist or not found: {app_name}"));
        }
    };
    let (name, spec) = app;
    let typ = spec.get("type").and_then(|v| v.as_str()).unwrap_or("");
    let path = spec.get("path").and_then(|v| v.as_str()).unwrap_or("");
    match typ {
        "uri" => {
            let p = path.trim();
            let lower = p.to_lowercase();
            if !(lower.starts_with("ms-settings:") || lower.starts_with("ms-clock:") || lower.starts_with("calculator:")) {
                return Err("Unsupported app URI scheme".to_string());
            }
            Command::new("explorer.exe").arg(p).spawn().map_err(|e| e.to_string())?;
            Ok(json!({"app": name, "launched": p}))
        }
        "exe" | "exe_args" => {
            let p = PathBuf::from(path);
            if !p.exists() { return Err(format!("Verified app path not found: {}", p.display())); }
            let canon = p.canonicalize().map_err(|e| e.to_string())?;
            let mut cmd = Command::new(&canon);
            if let Some(args) = spec.get("args").and_then(|v| v.as_array()) {
                for a in args { if let Some(s) = a.as_str() { cmd.arg(s); } }
            }
            cmd.spawn().map_err(|e| e.to_string())?;
            Ok(json!({"app": name, "launched": canon.to_string_lossy()}))
        }
        _ => Err("Unsupported app type".to_string()),
    }
}

fn open_url(url: &str) -> Result<Value, String> {
    let url = url.trim();
    if !(url.starts_with("http://") || url.starts_with("https://")) {
        return Err("Only http/https URLs are allowed".to_string());
    }
    if url.chars().any(|c| c.is_control() || c == '"' || c == '\'' ) {
        return Err("Invalid URL".to_string());
    }
    Command::new("explorer.exe").arg(url).spawn().map_err(|e| e.to_string())?;
    Ok(json!({"url": url}))
}

fn open_path(path: &str) -> Result<Value, String> {
    let raw = path.trim();
    if raw.is_empty() { return Err("path required".to_string()); }
    let p = path_allowed(Path::new(raw))?;
    if !p.exists() { return Err(format!("Path not found: {}", p.display())); }
    Command::new("explorer.exe").arg(&p).spawn().map_err(|e| e.to_string())?;
    Ok(json!({"path": p.to_string_lossy()}))
}

fn handle_request(req: Request) -> Response {
    let id = req.id.clone();
    let res = (|| -> Result<Value, String> {
        match req.cmd.as_str() {
            "ping" => Ok(json!({"pong": true, "version": env!("CARGO_PKG_VERSION")})),
            "launch_app" => {
                let app_name = req.args.get("app_name").and_then(|v| v.as_str()).ok_or("app_name required")?;
                launch_app(app_name)
            }
            "open_url" => {
                let url = req.args.get("url").and_then(|v| v.as_str()).ok_or("url required")?;
                open_url(url)
            }
            "open_path" => {
                let path = req.args.get("path").and_then(|v| v.as_str()).ok_or("path required")?;
                open_path(path)
            }
            _ => Err(format!("Unknown command: {}", req.cmd)),
        }
    })();
    match res {
        Ok(v) => Response::ok(id, v),
        Err(e) => Response::err(id, e),
    }
}

fn create_pipe(name: &str, first: bool) -> io::Result<windows_sys::Win32::Foundation::HANDLE> {
    let wide_name = wide(name);
    let flags = if first { FILE_FLAG_FIRST_PIPE_INSTANCE } else { 0 };
    let handle = unsafe {
        CreateNamedPipeW(
            wide_name.as_ptr(),
            PIPE_ACCESS_DUPLEX | flags,
            PIPE_TYPE_MESSAGE | PIPE_READMODE_MESSAGE | PIPE_WAIT,
            PIPE_UNLIMITED_INSTANCES,
            BUF_SIZE,
            BUF_SIZE,
            0,
            ptr::null_mut(),
        )
    };
    if handle == INVALID_HANDLE_VALUE {
        let err = unsafe { GetLastError() };
        return Err(io::Error::from_raw_os_error(err as i32));
    }
    Ok(handle)
}

fn read_request(handle: windows_sys::Win32::Foundation::HANDLE) -> io::Result<Request> {
    let mut buf = vec![0u8; BUF_SIZE as usize];
    let mut read: u32 = 0;
    let ok = unsafe { ReadFile(handle, buf.as_mut_ptr() as *mut _, BUF_SIZE, &mut read, ptr::null_mut()) };
    if ok == 0 {
        let err = unsafe { GetLastError() };
        return Err(io::Error::from_raw_os_error(err as i32));
    }
    let s = String::from_utf8_lossy(&buf[..read as usize]);
    serde_json::from_str(&s).map_err(|e| io::Error::new(io::ErrorKind::InvalidData, e))
}

fn write_response(handle: windows_sys::Win32::Foundation::HANDLE, resp: &Response) -> io::Result<()> {
    let bytes = serde_json::to_vec(resp).map_err(|e| io::Error::new(io::ErrorKind::InvalidData, e))?;
    let mut written: u32 = 0;
    let ok = unsafe { WriteFile(handle, bytes.as_ptr() as *const _, bytes.len() as u32, &mut written, ptr::null_mut()) };
    if ok == 0 {
        let err = unsafe { GetLastError() };
        return Err(io::Error::from_raw_os_error(err as i32));
    }
    Ok(())
}

fn serve_connection(handle: usize) {
    let handle = handle as windows_sys::Win32::Foundation::HANDLE;
    loop {
        match read_request(handle) {
            Ok(req) => {
                let resp = handle_request(req);
                if write_response(handle, &resp).is_err() { break; }
            }
            Err(_) => break,
        }
    }
    unsafe {
        DisconnectNamedPipe(handle);
        CloseHandle(handle);
    }
}

fn main() {
    let pipe_name = std::env::var("CARLA_AGENT_PIPE").unwrap_or_else(|_| DEFAULT_PIPE.to_string());
    eprintln!("carla_desktop_agent listening on {}", pipe_name);
    let mut first = true;
    loop {
        let handle = match create_pipe(&pipe_name, first) {
            Ok(h) => h,
            Err(e) => { eprintln!("pipe create error: {e}"); std::thread::sleep(Duration::from_millis(500)); continue; }
        };
        first = false;
        let connected = unsafe { ConnectNamedPipe(handle, ptr::null_mut()) };
        if connected == 0 {
            let err = unsafe { GetLastError() };
            // ERROR_PIPE_CONNECTED = 535 means client already connected
            if err != 535 { unsafe { CloseHandle(handle); } continue; }
        }
        let handle_usize = handle as usize;
        std::thread::spawn(move || serve_connection(handle_usize));
    }
}

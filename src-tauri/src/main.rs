#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use serde::Serialize;
use std::{
    fs::{self, File, OpenOptions},
    io::{BufRead, BufReader, Write},
    net::TcpListener,
    path::{Path, PathBuf},
    process::{Child, Command, Stdio},
    sync::{Arc, Mutex},
    thread,
    time::{Duration, Instant},
};
use tauri::{
    menu::{Menu, MenuItem},
    tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent},
    Emitter, Manager, State, WindowEvent,
};
use tauri_plugin_updater::UpdaterExt;
use url::Url;

#[cfg(windows)]
mod win_job {
    use windows_sys::Win32::Foundation::{CloseHandle, HANDLE};
    use windows_sys::Win32::System::JobObjects::{
        AssignProcessToJobObject, CreateJobObjectW, JobObjectExtendedLimitInformation,
        SetInformationJobObject, JOBOBJECT_EXTENDED_LIMIT_INFORMATION,
        JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
    };
    use windows_sys::Win32::System::Threading::PROCESS_ALL_ACCESS;
    use std::mem::zeroed;

    pub struct Job(usize);
    unsafe impl Send for Job {}
    impl Job {
        pub fn new() -> Option<Self> {
            unsafe {
                let job = CreateJobObjectW(std::ptr::null_mut(), std::ptr::null());
                if job.is_null() { return None; }
                let mut info: JOBOBJECT_EXTENDED_LIMIT_INFORMATION = zeroed();
                info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
                let ok = SetInformationJobObject(
                    job,
                    JobObjectExtendedLimitInformation,
                    &info as *const _ as *const _,
                    std::mem::size_of::<JOBOBJECT_EXTENDED_LIMIT_INFORMATION>() as u32,
                );
                if ok == 0 { CloseHandle(job); return None; }
                Some(Job(job as usize))
            }
        }
        pub fn assign_pid(&self, pid: u32) {
            unsafe {
                let proc = windows_sys::Win32::System::Threading::OpenProcess(PROCESS_ALL_ACCESS, 0, pid);
                if proc.is_null() { return; }
                let _ = AssignProcessToJobObject(self.0 as HANDLE, proc);
                CloseHandle(proc);
            }
        }
    }
    impl Drop for Job {
        fn drop(&mut self) { unsafe { CloseHandle(self.0 as HANDLE); } }
    }
}

#[derive(Clone, Serialize)]
struct BackendState {
    status: String,
    url: Option<String>,
    port: Option<u16>,
    pid: Option<u32>,
    message: String,
    log_file: Option<String>,
}

struct BackendManager {
    child: Option<Child>,
    state: BackendState,
    log_path: PathBuf,
    project_dir: PathBuf,
    broker_child: Option<Child>,
    #[cfg(windows)]
    job: Option<win_job::Job>,
}

type SharedBackend = Arc<Mutex<BackendManager>>;

fn now_stamp() -> String {
    let secs = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .unwrap_or_default()
        .as_secs();
    secs.to_string()
}

fn project_dir() -> PathBuf {
    if let Ok(p) = std::env::var("CARLA_PROJECT_DIR") {
        let pb = PathBuf::from(p);
        if pb.exists() { return pb; }
    }
    let exe = std::env::current_exe().unwrap_or_else(|_| std::env::current_dir().unwrap());
    // dev: src-tauri/target/debug/carla-tauri.exe -> repo root is 4 levels up
    for ancestor in exe.ancestors().take(8) {
        if ancestor.join("app.py").exists() && ancestor.join("static").exists() {
            return ancestor.to_path_buf();
        }
    }
    std::env::current_dir().unwrap_or_else(|_| PathBuf::from("."))
}

fn data_dir(project: &Path) -> PathBuf {
    if let Ok(p) = std::env::var("JARVIS_DATA_DIR") {
        let pb = PathBuf::from(p);
        let _ = fs::create_dir_all(&pb);
        return pb;
    }
    let legacy = project.join("data");
    if legacy.join("jarvis.db").exists() {
        return legacy;
    }
    if let Ok(local) = std::env::var("LOCALAPPDATA") {
        let pb = PathBuf::from(local).join("CARLA");
        let _ = fs::create_dir_all(&pb);
        return pb;
    }
    let pb = legacy;
    let _ = fs::create_dir_all(&pb);
    pb
}

fn logs_dir(project: &Path) -> PathBuf {
    let dir = data_dir(project).join("logs");
    let _ = fs::create_dir_all(&dir);
    dir
}

fn find_free_port() -> Option<u16> {
    if let Ok(p) = std::env::var("CARLA_BACKEND_PORT") {
        if let Ok(port) = p.parse::<u16>() {
            if TcpListener::bind(("127.0.0.1", port)).is_ok() { return Some(port); }
        }
    }
    for port in 8765u16..8815u16 {
        if TcpListener::bind(("127.0.0.1", port)).is_ok() {
            return Some(port);
        }
    }
    TcpListener::bind(("127.0.0.1", 0)).ok().and_then(|l| l.local_addr().ok().map(|a| a.port()))
}

fn bundled_backend_exe(resource_dir: &Path) -> Option<PathBuf> {
    let candidates = [
        resource_dir.join("backend").join("carla-backend.exe"),
        resource_dir.join("backend").join("carla-backend").join("carla-backend.exe"),
        resource_dir.join("carla-backend.exe"),
    ];
    candidates.into_iter().find(|p| p.exists())
}

fn broker_executable(project: &Path, resource_dir: Option<&Path>) -> Option<PathBuf> {
    if let Ok(p) = std::env::var("CARLA_AGENT_EXE") {
        let pb = PathBuf::from(p);
        if pb.exists() { return Some(pb); }
    }
    if let Some(rd) = resource_dir {
        for c in [
            rd.join("backend").join("desktop_agent_rs").join("target").join("release").join("carla_desktop_agent.exe"),
            rd.join("backend").join("carla_desktop_agent.exe"),
            rd.join("carla_desktop_agent.exe"),
        ] {
            if c.exists() { return Some(c); }
        }
    }
    for c in [
        project.join("desktop_agent_rs").join("target").join("release").join("carla_desktop_agent.exe"),
        project.join("desktop_agent_rs").join("target").join("debug").join("carla_desktop_agent.exe"),
    ] {
        if c.exists() { return Some(c); }
    }
    None
}

fn start_broker(project: &Path, resource_dir: Option<&Path>, log_path: &Path) -> Option<Child> {
    let exe = broker_executable(project, resource_dir)?;
    let mut cmd = Command::new(&exe);
    cmd.current_dir(exe.parent().unwrap_or(project))
        .env("CARLA_AGENT_PIPE", std::env::var("CARLA_AGENT_PIPE").unwrap_or_else(|_| r"\\.\pipe\carla-desktop-agent".to_string()))
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());
    append_log(log_path, &format!("starting broker: {}", exe.display()));
    match cmd.spawn() {
        Ok(mut child) => {
            if let Some(out) = child.stdout.take() { spawn_log_reader(out, log_path.to_path_buf(), "broker-stdout"); }
            if let Some(err) = child.stderr.take() { spawn_log_reader(err, log_path.to_path_buf(), "broker-stderr"); }
            Some(child)
        }
        Err(e) => {
            append_log(log_path, &format!("broker spawn failed: {}", e));
            None
        }
    }
}

fn python_executable(project: &Path) -> PathBuf {
    if let Ok(p) = std::env::var("CARLA_PYTHON") {
        let pb = PathBuf::from(p);
        if pb.exists() { return pb; }
    }
    let venv = project.join(".venv").join("Scripts").join("python.exe");
    if venv.exists() { return venv; }
    PathBuf::from("python")
}

fn backend_command(project: &Path, port: u16, data_dir: &Path, resource_dir: Option<&Path>) -> (Command, String) {
    if let Ok(exe) = std::env::var("CARLA_BACKEND_EXE") {
        let pb = PathBuf::from(exe);
        if pb.exists() {
            let mut cmd = Command::new(&pb);
            cmd.arg("--host").arg("127.0.0.1")
                .arg("--port").arg(port.to_string())
                .arg("--data-dir").arg(data_dir.to_string_lossy().to_string());
            return (cmd, pb.to_string_lossy().to_string());
        }
    }
    if let Some(rd) = resource_dir {
        if let Some(exe) = bundled_backend_exe(rd) {
            let mut cmd = Command::new(&exe);
            cmd.current_dir(exe.parent().unwrap_or(rd));
            cmd.arg("--host").arg("127.0.0.1")
                .arg("--port").arg(port.to_string())
                .arg("--data-dir").arg(data_dir.to_string_lossy().to_string());
            return (cmd, exe.to_string_lossy().to_string());
        }
    }
    let py = python_executable(project);
    let mut cmd = Command::new(&py);
    cmd.current_dir(project)
        .arg("-m").arg("uvicorn").arg("app:app")
        .arg("--host").arg("127.0.0.1")
        .arg("--port").arg(port.to_string())
        .env("PYTHONUNBUFFERED", "1")
        .env("JARVIS_DATA_DIR", data_dir.to_string_lossy().to_string());
    (cmd, py.to_string_lossy().to_string())
}

fn append_log(log_path: &Path, line: &str) {
    if let Ok(mut f) = OpenOptions::new().create(true).append(true).open(log_path) {
        let _ = writeln!(f, "{}", line);
    }
}

fn spawn_log_reader<R: std::io::Read + Send + 'static>(reader: R, log_path: PathBuf, prefix: &'static str) {
    thread::spawn(move || {
        let buf = BufReader::new(reader);
        for line in buf.lines().flatten() {
            append_log(&log_path, &format!("[{}] {}", prefix, line));
        }
    });
}

fn health_ok(port: u16) -> bool {
    let url = format!("http://127.0.0.1:{}/api/health", port);
    let client = match reqwest::blocking::Client::builder().timeout(Duration::from_secs(2)).build() {
        Ok(c) => c,
        Err(_) => return false,
    };
    match client.get(&url).send() {
        Ok(resp) => resp.status().is_success(),
        Err(_) => false,
    }
}

fn set_state(manager: &SharedBackend, status: &str, message: impl Into<String>, url: Option<String>, port: Option<u16>, pid: Option<u32>) {
    if let Ok(mut m) = manager.lock() {
        m.state.status = status.to_string();
        m.state.message = message.into();
        m.state.url = url;
        m.state.port = port;
        m.state.pid = pid;
        m.state.log_file = Some(m.log_path.to_string_lossy().to_string());
    }
}

fn stop_backend(manager: &SharedBackend) {
    let (child, pid, broker_child) = {
        let mut m = match manager.lock() { Ok(v) => v, Err(_) => return };
        m.state.status = "stopping".to_string();
        m.state.message = "Stopping backend...".to_string();
        let pid = m.state.pid;
        #[cfg(windows)]
        { m.job = None; } // dropping job kills process tree if kill-on-close set
        (m.child.take(), pid, m.broker_child.take())
    };
    if let Some(mut child) = child {
        let _ = child.kill();
        let _ = child.wait();
    }
    #[cfg(windows)]
    if let Some(pid) = pid {
        let _ = Command::new("taskkill").args(["/PID", &pid.to_string(), "/T", "/F"]).output();
    }
    if let Some(mut bc) = broker_child {
        let _ = bc.kill();
        let _ = bc.wait();
    }
    if let Ok(mut m) = manager.lock() {
        m.state.status = "stopped".to_string();
        m.state.message = "Backend stopped.".to_string();
        m.state.pid = None;
        m.state.url = None;
        m.state.port = None;
    }
}

fn start_backend(manager: SharedBackend, resource_dir: Option<PathBuf>) {
    {
        let mut m = match manager.lock() { Ok(v) => v, Err(_) => return };
        if let Some(ref mut child) = m.child {
            if let Ok(None) = child.try_wait() {
                m.state.message = "Backend already running.".to_string();
                return;
            }
        }
        m.child = None;
        #[cfg(windows)]
        { m.job = win_job::Job::new(); }
        m.state.status = "starting".to_string();
        m.state.message = "Starting Python backend...".to_string();
        m.state.url = None;
        m.state.port = None;
        m.state.pid = None;
    }

    let (project, log_path) = {
        let m = match manager.lock() { Ok(v) => v, Err(_) => return };
        (m.project_dir.clone(), m.log_path.clone())
    };
    let _ = File::create(&log_path);
    append_log(&log_path, &format!("=== CARLA backend start {} ===", now_stamp()));
    append_log(&log_path, &format!("project_dir={}", project.display()));

    let port = match find_free_port() {
        Some(p) => p,
        None => {
            set_state(&manager, "error", "No free port found", None, None, None);
            return;
        }
    };
    let dd = data_dir(&project);
    let broker_child = start_broker(&project, resource_dir.as_deref(), &log_path);
    let (mut cmd, cmd_desc) = backend_command(&project, port, &dd, resource_dir.as_deref());
    append_log(&log_path, &format!("backend_cmd={} port={} data_dir={}", cmd_desc, port, dd.display()));
    cmd.env("PYTHONUNBUFFERED", "1")
        .env("JARVIS_DATA_DIR", dd.to_string_lossy().to_string())
        .env("JARVIS_DESKTOP_AGENT", std::env::var("JARVIS_DESKTOP_AGENT").unwrap_or_else(|_| "on".to_string()))
        .env("CARLA_AGENT_PIPE", std::env::var("CARLA_AGENT_PIPE").unwrap_or_else(|_| r"\\.\pipe\carla-desktop-agent".to_string()))
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());

    let mut child = match cmd.spawn() {
        Ok(c) => c,
        Err(e) => {
            let msg = format!("Failed to spawn backend: {}. Command: {}", e, cmd_desc);
            append_log(&log_path, &msg);
            set_state(&manager, "error", msg, None, Some(port), None);
            return;
        }
    };

    let pid = child.id();
    #[cfg(windows)]
    {
        if let Ok(m) = manager.lock() {
            if let Some(ref job) = m.job { job.assign_pid(pid); }
        }
    }
    if let Some(out) = child.stdout.take() { spawn_log_reader(out, log_path.clone(), "stdout"); }
    if let Some(err) = child.stderr.take() { spawn_log_reader(err, log_path.clone(), "stderr"); }

    {
        if let Ok(mut m) = manager.lock() {
            m.child = Some(child);
            m.broker_child = broker_child;
            m.state.status = "starting".to_string();
            m.state.message = format!("Backend process started (pid {}). Waiting for health...", pid);
            m.state.port = Some(port);
            m.state.pid = Some(pid);
            m.state.log_file = Some(log_path.to_string_lossy().to_string());
        }
    }

    let manager_for_wait = manager.clone();
    thread::spawn(move || {
        let start = Instant::now();
        let timeout = Duration::from_secs(60);
        loop {
            let (pid, port) = {
                let mut m = match manager_for_wait.lock() { Ok(v) => v, Err(_) => return };
                let port = m.state.port.unwrap_or(port);
                let pid = m.state.pid;
                if let Some(ref mut child) = m.child {
                    match child.try_wait() {
                        Ok(Some(status)) => {
                            let msg = format!("Backend exited before ready: {}. See log: {}", status, m.log_path.display());
                            m.state.status = "error".to_string();
                            m.state.message = msg;
                            m.state.pid = None;
                            m.state.url = None;
                            return;
                        }
                        Ok(None) => {}
                        Err(e) => {
                            m.state.status = "error".to_string();
                            m.state.message = format!("Failed checking backend process: {}", e);
                            m.state.pid = None;
                            m.state.url = None;
                            return;
                        }
                    }
                }
                (pid, port)
            };

            if health_ok(port) {
                let url = format!("http://127.0.0.1:{}/", port);
                append_log(&log_path, &format!("backend ready url={}", url));
                set_state(&manager_for_wait, "ready", "Backend ready", Some(url), Some(port), pid);
                break;
            }
            if start.elapsed() > timeout {
                let msg = format!("Backend health check timed out. See log: {}", log_path.display());
                append_log(&log_path, &msg);
                set_state(&manager_for_wait, "error", msg, None, Some(port), pid);
                break;
            }
            thread::sleep(Duration::from_millis(500));
        }

        // Monitor after ready
        loop {
            thread::sleep(Duration::from_secs(2));
            let mut m = match manager_for_wait.lock() { Ok(v) => v, Err(_) => return };
            let Some(ref mut child) = m.child else { return; };
            match child.try_wait() {
                Ok(Some(status)) => {
                    if m.state.status == "stopping" || m.state.status == "stopped" { return; }
                    m.state.status = "crashed".to_string();
                    m.state.message = format!("Backend process exited: {}. See log: {}", status, m.log_path.display());
                    m.state.url = None;
                    m.state.pid = None;
                    return;
                }
                Ok(None) => {}
                Err(e) => {
                    m.state.status = "crashed".to_string();
                    m.state.message = format!("Backend monitor error: {}", e);
                    m.state.url = None;
                    m.state.pid = None;
                    return;
                }
            }
        }
    });
}

#[tauri::command]
fn backend_status(state: State<'_, SharedBackend>) -> BackendState {
    state.lock().map(|m| m.state.clone()).unwrap_or(BackendState {
        status: "error".into(), url: None, port: None, pid: None,
        message: "State lock poisoned".into(), log_file: None,
    })
}

#[tauri::command]
fn restart_backend(app: tauri::AppHandle, state: State<'_, SharedBackend>) -> BackendState {
    let manager = state.inner().clone();
    stop_backend(&manager);
    let resource_dir = app.path().resource_dir().ok();
    start_backend(manager.clone(), resource_dir);
    backend_status(state)
}

#[tauri::command]
fn quit_app(app: tauri::AppHandle, state: State<'_, SharedBackend>) {
    stop_backend(state.inner());
    app.exit(0);
}

#[derive(Clone, Serialize)]
struct UpdateInfo {
    available: bool,
    current_version: String,
    version: Option<String>,
    date: Option<String>,
    body: Option<String>,
    channel: String,
}

fn update_channel_name(project: &Path) -> String {
    if let Ok(v) = std::env::var("CARLA_UPDATE_CHANNEL") {
        let v = v.trim().to_lowercase();
        if v == "stable" || v == "beta" { return v; }
    }
    let channel_file = data_dir(project).join("update-channel.txt");
    if let Ok(v) = fs::read_to_string(&channel_file) {
        let v = v.trim().to_lowercase();
        if v == "stable" || v == "beta" { return v; }
    }
    let current = env!("CARGO_PKG_VERSION");
    if current.contains('-') { "beta".to_string() } else { "stable".to_string() }
}

fn updater_endpoints(channel: &str) -> Vec<Url> {
    let base = std::env::var("CARLA_UPDATE_ENDPOINT_BASE")
        .unwrap_or_else(|_| "https://github.com/veroteknic/jarvis-mvp/releases".to_string());
    let base = base.trim_end_matches('/');
    let name = if channel == "beta" { "latest-beta.json" } else { "latest.json" };
    // Stable channel checks stable endpoint only. Beta checks beta endpoint only.
    let url = format!("{}/latest/download/{}", base, name);
    Url::parse(&url).into_iter().collect()
}

#[tauri::command]
fn app_version() -> String {
    env!("CARGO_PKG_VERSION").to_string()
}

#[tauri::command]
fn update_channel(state: State<'_, SharedBackend>) -> String {
    let project = state.lock().map(|m| m.project_dir.clone()).unwrap_or_else(|_| project_dir());
    update_channel_name(&project)
}

#[tauri::command]
async fn check_for_update(app: tauri::AppHandle, state: State<'_, SharedBackend>) -> Result<UpdateInfo, String> {
    let project = state.lock().map(|m| m.project_dir.clone()).map_err(|_| "state lock poisoned".to_string())?;
    let channel = update_channel_name(&project);
    let endpoints = updater_endpoints(&channel);
    let mut builder = app.updater_builder();
    if !endpoints.is_empty() {
        builder = builder.endpoints(endpoints).map_err(|e| e.to_string())?;
    }
    let updater = builder.build().map_err(|e| e.to_string())?;
    let update = updater.check().await.map_err(|e| e.to_string())?;
    let current = app.package_info().version.to_string();
    if let Some(u) = update {
        let version = u.version.clone();
        let is_prerelease = version.contains('-');
        if channel == "stable" && is_prerelease {
            return Ok(UpdateInfo { available: false, current_version: current, version: Some(version), date: u.date.map(|d| d.to_string()), body: u.body.clone(), channel });
        }
        Ok(UpdateInfo { available: true, current_version: current, version: Some(version), date: u.date.map(|d| d.to_string()), body: u.body.clone(), channel })
    } else {
        Ok(UpdateInfo { available: false, current_version: current, version: None, date: None, body: None, channel })
    }
}

#[tauri::command]
async fn install_update(app: tauri::AppHandle, state: State<'_, SharedBackend>) -> Result<String, String> {
    let project = state.lock().map(|m| m.project_dir.clone()).map_err(|_| "state lock poisoned".to_string())?;
    let channel = update_channel_name(&project);
    let endpoints = updater_endpoints(&channel);
    let mut builder = app.updater_builder();
    if !endpoints.is_empty() {
        builder = builder.endpoints(endpoints).map_err(|e| e.to_string())?;
    }
    let updater = builder.build().map_err(|e| e.to_string())?;
    let Some(update) = updater.check().await.map_err(|e| e.to_string())? else {
        return Err("No update available".to_string());
    };
    let version = update.version.clone();
    let is_prerelease = version.contains('-');
    if channel == "stable" && is_prerelease {
        return Err("Stable channel refused prerelease update".to_string());
    }

    let app_for_progress = app.clone();
    let version_for_progress = version.clone();
    let mut downloaded: u64 = 0;
    let bytes = update.download(
        move |chunk_len, content_len| {
            downloaded += chunk_len as u64;
            let _ = app_for_progress.emit("update-progress", serde_json::json!({
                "downloaded": downloaded,
                "total": content_len,
                "version": version_for_progress,
            }));
        },
        || {},
    ).await.map_err(|e| format!("Download failed: {e}"))?;

    // Stop backend before installing to avoid file locks.
    stop_backend(state.inner());
    update.install(bytes).map_err(|e| format!("Install failed: {e}"))?;
    Ok(version)
}

fn show_main_window(app: &tauri::AppHandle) {
    if let Some(w) = app.get_webview_window("main") {
        let _ = w.show();
        let _ = w.unminimize();
        let _ = w.set_focus();
    }
}

fn main() {
    let project = project_dir();
    let log_path = logs_dir(&project).join(format!("tauri-backend-{}.log", now_stamp()));
    let manager: SharedBackend = Arc::new(Mutex::new(BackendManager {
        child: None,
        broker_child: None,
        log_path: log_path.clone(),
        project_dir: project.clone(),
        #[cfg(windows)]
        job: None,
        state: BackendState {
            status: "initializing".into(),
            url: None,
            port: None,
            pid: None,
            message: "Initializing CARLA desktop shell...".into(),
            log_file: Some(log_path.to_string_lossy().to_string()),
        },
    }));

    let startup_manager = manager.clone();
    let tray_manager = manager.clone();
    let exit_manager = manager.clone();

    tauri::Builder::default()
        .plugin(tauri_plugin_single_instance::init(|app, _args, _cwd| {
            show_main_window(app);
        }))
        .plugin(tauri_plugin_updater::Builder::new().build())
        .plugin(tauri_plugin_process::init())
        .manage(manager.clone())
        .invoke_handler(tauri::generate_handler![backend_status, restart_backend, quit_app, check_for_update, install_update, app_version, update_channel])
        .setup(move |app| {
            let startup_resource = app.path().resource_dir().ok();
            let tray_resource = app.path().resource_dir().ok();
            let show = MenuItem::with_id(app, "show", "Show CARLA", true, None::<&str>)?;
            let restart = MenuItem::with_id(app, "restart", "Restart Backend", true, None::<&str>)?;
            let update = MenuItem::with_id(app, "update", "Check for Updates", true, None::<&str>)?;
            let quit = MenuItem::with_id(app, "quit", "Quit", true, None::<&str>)?;
            let menu = Menu::with_items(app, &[&show, &restart, &update, &quit])?;

            let mut tray = TrayIconBuilder::new()
                .menu(&menu)
                .tooltip("CARLA")
                .on_menu_event({
                    let tray_manager = tray_manager.clone();
                    move |app, event| match event.id().as_ref() {
                        "show" => show_main_window(app),
                        "restart" => {
                            let m = tray_manager.clone();
                            stop_backend(&m);
                            start_backend(m, tray_resource.clone());
                        }
                        "update" => {
                            let _ = app.emit("update-check-requested", ());
                            show_main_window(app);
                        }
                        "quit" => {
                            stop_backend(&tray_manager);
                            app.exit(0);
                        }
                        _ => {}
                    }
                })
                .on_tray_icon_event(|tray, event| {
                    if let TrayIconEvent::Click { button: MouseButton::Left, button_state: MouseButtonState::Up, .. } = event {
                        show_main_window(tray.app_handle());
                    }
                });
            if let Some(icon) = app.default_window_icon() {
                tray = tray.icon(icon.clone());
            }
            let _tray = tray.build(app)?;

            start_backend(startup_manager.clone(), startup_resource.clone());
            Ok(())
        })
        .on_window_event(move |window, event| {
            if let WindowEvent::CloseRequested { api, .. } = event {
                // Keep CARLA running in tray; use tray Quit to fully exit.
                let _ = window.hide();
                api.prevent_close();
            }
        })
        .build(tauri::generate_context!())
        .expect("error while building CARLA Tauri app")
        .run(move |_app_handle, event| {
            if let tauri::RunEvent::ExitRequested { .. } = event {
                stop_backend(&exit_manager);
            }
        });
}

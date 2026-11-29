mod auth;
mod broker;
mod policy;
mod protocol;

use protocol::{BrokerRequest, BrokerResponse};
use std::io;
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

fn wide(s: &str) -> Vec<u16> {
    use std::ffi::OsStr;
    use std::os::windows::ffi::OsStrExt;
    OsStr::new(s).encode_wide().chain(std::iter::once(0)).collect()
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

fn read_request(handle: windows_sys::Win32::Foundation::HANDLE) -> io::Result<BrokerRequest> {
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

fn write_response(handle: windows_sys::Win32::Foundation::HANDLE, resp: &BrokerResponse) -> io::Result<()> {
    let bytes = serde_json::to_vec(resp).map_err(|e| io::Error::new(io::ErrorKind::InvalidData, e))?;
    let mut written: u32 = 0;
    let ok = unsafe { WriteFile(handle, bytes.as_ptr() as *const _, bytes.len() as u32, &mut written, ptr::null_mut()) };
    if ok == 0 {
        let err = unsafe { GetLastError() };
        return Err(io::Error::from_raw_os_error(err as i32));
    }
    Ok(())
}

fn handle_request(pipe_name: &str, req: BrokerRequest) -> BrokerResponse {
    let req_id = req.request_id();
    let cap = req.capability_name().to_string();

    // broker.info and ping allowed without auth for local discovery? No - keep auth required except maybe none; use token.
    let token = req.auth.as_ref().and_then(|a| a.token.as_deref());
    if let Err(code) = auth::validate_token(pipe_name, token) {
        return BrokerResponse::err(req_id, &cap, "denied", code, "Local broker authentication failed", None);
    }

    broker::handle(req)
}

fn serve_connection(handle: usize, pipe_name: String) {
    let handle = handle as windows_sys::Win32::Foundation::HANDLE;
    loop {
        match read_request(handle) {
            Ok(req) => {
                let resp = handle_request(&pipe_name, req);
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
    let token = auth::generate_token();
    match auth::write_session(&pipe_name, &token) {
        Ok(p) => eprintln!("carla_desktop_agent session file: {}", p.display()),
        Err(e) => eprintln!("carla_desktop_agent failed to write session file: {e}"),
    }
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
            if err != 535 { unsafe { CloseHandle(handle); } continue; }
        }
        let handle_usize = handle as usize;
        let pipe = pipe_name.clone();
        std::thread::spawn(move || serve_connection(handle_usize, pipe));
    }
}

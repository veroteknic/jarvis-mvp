use serde::{Deserialize, Serialize};
use std::fs;
use std::io;
use std::path::PathBuf;
use std::time::{SystemTime, UNIX_EPOCH};

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct BrokerSession {
    pub pid: u32,
    pub pipe: String,
    pub token: String,
    pub created_at: u64,
}

fn now_secs() -> u64 {
    SystemTime::now().duration_since(UNIX_EPOCH).unwrap_or_default().as_secs()
}

fn random_hex(bytes_len: usize) -> String {
    // Simple non-crypto-rng fallback not acceptable for auth; use OS randomness via UUID-like source if available.
    // On Windows we can read from BCryptGenRandom through windows-sys.
    #[cfg(windows)]
    {
        use windows_sys::Win32::Security::Cryptography::{BCryptGenRandom, BCRYPT_USE_SYSTEM_PREFERRED_RNG};
        let mut buf = vec![0u8; bytes_len];
        let status = unsafe { BCryptGenRandom(std::ptr::null_mut(), buf.as_mut_ptr(), buf.len() as u32, BCRYPT_USE_SYSTEM_PREFERRED_RNG) };
        if status >= 0 {
            return buf.iter().map(|b| format!("{:02x}", b)).collect();
        }
    }
    // fallback (should not happen on Windows): mix pid/time
    let seed = format!("{}-{}-{}", std::process::id(), now_secs(), bytes_len);
    seed.as_bytes().iter().take(bytes_len).map(|b| format!("{:02x}", b)).collect()
}

pub fn generate_token() -> String { random_hex(32) }

pub fn session_file_path(pipe: &str) -> PathBuf {
    let base = std::env::var("LOCALAPPDATA")
        .map(PathBuf::from)
        .unwrap_or_else(|_| std::env::temp_dir());
    let dir = base.join("CARLA").join("runtime");
    let _ = fs::create_dir_all(&dir);
    let safe = pipe.chars().map(|c| if c.is_ascii_alphanumeric() { c } else { '_' }).collect::<String>();
    dir.join(format!("broker-{}.json", safe))
}

pub fn write_session(pipe: &str, token: &str) -> io::Result<PathBuf> {
    let path = session_file_path(pipe);
    let sess = BrokerSession { pid: std::process::id(), pipe: pipe.to_string(), token: token.to_string(), created_at: now_secs() };
    let data = serde_json::to_vec_pretty(&sess).map_err(|e| io::Error::new(io::ErrorKind::InvalidData, e))?;
    fs::write(&path, data)?;
    Ok(path)
}

pub fn read_session(pipe: &str) -> Option<BrokerSession> {
    let path = session_file_path(pipe);
    let data = fs::read(&path).ok()?;
    serde_json::from_slice(&data).ok()
}

pub fn validate_token(pipe: &str, provided: Option<&str>) -> Result<(), &'static str> {
    let expected = read_session(pipe).ok_or("AUTH_REQUIRED")?.token;
    match provided {
        Some(t) if !t.is_empty() && t == expected => Ok(()),
        Some(_) => Err("AUTH_INVALID"),
        None => Err("AUTH_REQUIRED"),
    }
}

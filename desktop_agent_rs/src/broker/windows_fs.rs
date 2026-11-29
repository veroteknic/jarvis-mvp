use serde_json::{json, Value};
use std::fs;
use std::path::{Path, PathBuf};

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

fn canonicalize_existing(path: &Path) -> Result<PathBuf, (String, String)> {
    path.canonicalize().map_err(|e| ("PATH_NOT_FOUND".to_string(), format!("Invalid or missing path {}: {}", path.display(), e)))
}

fn ensure_allowed(path: &Path) -> Result<PathBuf, (String, String)> {
    let canon = canonicalize_existing(path)?;
    let canon_s = canon.to_string_lossy().to_lowercase();
    for root in allowed_roots() {
        let root_s = root.to_string_lossy().to_lowercase();
        if canon_s == root_s || canon_s.starts_with(&(root_s + "\\")) {
            return Ok(canon);
        }
    }
    Err(("PATH_DENIED".to_string(), format!("Path outside allowed roots: {}", canon.display())))
}

pub fn inspect_path(args: &Value) -> Result<Value, (String, String)> {
    let raw = str_arg(args, "path").ok_or(("INVALID_REQUEST".to_string(), "path required".to_string()))?;
    let p = ensure_allowed(Path::new(&raw))?;
    let meta = fs::metadata(&p).map_err(|e| ("EXECUTION_FAILED".to_string(), e.to_string()))?;
    let kind = if meta.is_dir() { "dir" } else if meta.is_file() { "file" } else { "other" };
    Ok(json!({
        "ok": true,
        "path": p.to_string_lossy(),
        "exists": true,
        "kind": kind,
        "is_dir": meta.is_dir(),
        "is_file": meta.is_file(),
        "readonly": meta.permissions().readonly(),
        "size": meta.len(),
    }))
}

pub fn list_dir(args: &Value) -> Result<Value, (String, String)> {
    let raw = str_arg(args, "path").ok_or(("INVALID_REQUEST".to_string(), "path required".to_string()))?;
    let p = ensure_allowed(Path::new(&raw))?;
    if !p.is_dir() {
        return Err(("INVALID_REQUEST".to_string(), format!("Not a directory: {}", p.display())));
    }
    let limit = args.get("limit").and_then(|v| v.as_u64()).unwrap_or(200).clamp(1, 500) as usize;
    let rd = fs::read_dir(&p).map_err(|e| ("EXECUTION_FAILED".to_string(), e.to_string()))?;
    let mut items = Vec::new();
    for entry in rd.flatten() {
        let path = entry.path();
        let Ok(meta) = entry.metadata() else { continue; };
        let kind = if meta.is_dir() { "dir" } else if meta.is_file() { "file" } else { "other" };
        items.push(json!({
            "name": entry.file_name().to_string_lossy(),
            "path": path.to_string_lossy(),
            "kind": kind,
            "size": meta.len(),
            "readonly": meta.permissions().readonly(),
        }));
        if items.len() >= limit { break; }
    }
    items.sort_by(|a,b| {
        let ad = a.get("kind").and_then(|v| v.as_str()) == Some("dir");
        let bd = b.get("kind").and_then(|v| v.as_str()) == Some("dir");
        bd.cmp(&ad).then_with(|| a.get("name").and_then(|v| v.as_str()).cmp(&b.get("name").and_then(|v| v.as_str())))
    });
    Ok(json!({"ok": true, "path": p.to_string_lossy(), "items": items}))
}

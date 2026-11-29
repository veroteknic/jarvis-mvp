use serde_json::{json, Value};
use std::process::Command;

fn run_powershell(script: &str) -> Result<String, (String, String)> {
    let out = Command::new("powershell")
        .args(["-NoProfile", "-NonInteractive", "-Command", script])
        .output()
        .map_err(|e| ("EXECUTION_FAILED".to_string(), e.to_string()))?;
    if !out.status.success() {
        let stderr = String::from_utf8_lossy(&out.stderr).trim().to_string();
        let stdout = String::from_utf8_lossy(&out.stdout).trim().to_string();
        let msg = if !stderr.is_empty() { stderr } else { stdout };
        return Err(("EXECUTION_FAILED".to_string(), if msg.is_empty() { "PowerShell command failed".to_string() } else { msg }));
    }
    Ok(String::from_utf8_lossy(&out.stdout).trim().to_string())
}

fn parse_json_or_empty_array(s: &str) -> Value {
    if s.is_empty() { return json!([]); }
    serde_json::from_str(s).unwrap_or_else(|_| json!([]))
}

pub fn list_windows(args: &Value) -> Result<Value, (String, String)> {
    let limit = args.get("limit").and_then(|v| v.as_u64()).unwrap_or(30).clamp(1, 100);
    let ps = format!(
        "Get-Process | Where-Object {{$_.MainWindowTitle}} | Select-Object -First {} Id,ProcessName,MainWindowTitle | ConvertTo-Json -Compress",
        limit
    );
    let out = run_powershell(&ps)?;
    let mut data = parse_json_or_empty_array(&out);
    if data.is_object() { data = json!([data]); }
    let windows: Vec<Value> = data.as_array().cloned().unwrap_or_default().into_iter().filter_map(|d| {
        Some(json!({
            "pid": d.get("Id").cloned().unwrap_or(Value::Null),
            "process": d.get("ProcessName").cloned().unwrap_or(Value::Null),
            "title": d.get("MainWindowTitle").cloned().unwrap_or(Value::Null),
        }))
    }).collect();
    Ok(json!({"ok": true, "windows": windows}))
}

pub fn snapshot(args: &Value) -> Result<Value, (String, String)> {
    let windows = list_windows(args)?;
    let procs_limit = args.get("process_limit").and_then(|v| v.as_u64()).unwrap_or(20).clamp(1, 100);
    let ps = format!(
        "Get-Process | Sort-Object CPU -Descending | Select-Object -First {} Id,ProcessName,CPU,WorkingSet64 | ConvertTo-Json -Compress",
        procs_limit
    );
    let out = run_powershell(&ps)?;
    let mut data = parse_json_or_empty_array(&out);
    if data.is_object() { data = json!([data]); }
    let processes: Vec<Value> = data.as_array().cloned().unwrap_or_default().into_iter().map(|d| {
        json!({
            "pid": d.get("Id").cloned().unwrap_or(Value::Null),
            "name": d.get("ProcessName").cloned().unwrap_or(Value::Null),
            "cpu": d.get("CPU").cloned().unwrap_or(Value::Null),
            "memory_bytes": d.get("WorkingSet64").cloned().unwrap_or(Value::Null),
        })
    }).collect();
    Ok(json!({
        "ok": true,
        "windows": windows.get("windows").cloned().unwrap_or(json!([])),
        "processes": processes,
    }))
}

pub fn system_info(_args: &Value) -> Result<Value, (String, String)> {
    let ps = r#"$o = [ordered]@{
  platform = [System.Runtime.InteropServices.RuntimeInformation]::OSDescription
  system = 'Windows'
  release = [Environment]::OSVersion.Version.ToString()
  version = [Environment]::OSVersion.VersionString
  machine = $env:PROCESSOR_ARCHITECTURE
  processor = $env:PROCESSOR_IDENTIFIER
  python = ''
  user = $env:USERNAME
  hostname = $env:COMPUTERNAME
}; $o | ConvertTo-Json -Compress"#;
    let out = run_powershell(ps)?;
    let v: Value = serde_json::from_str(&out).unwrap_or_else(|_| json!({"raw": out}));
    Ok(json!({"ok": true, "system": v}))
}

pub fn focus_window(args: &Value) -> Result<Value, (String, String)> {
    let title = args.get("title").and_then(|v| v.as_str()).map(|s| s.trim().to_string()).filter(|s| !s.is_empty());
    let pid = args.get("pid").and_then(|v| v.as_i64());
    if title.is_none() && pid.is_none() {
        return Err(("INVALID_REQUEST".to_string(), "title or pid required".to_string()));
    }
    let script = if let Some(pid) = pid {
        format!(
            "$p=Get-Process -Id {} -ErrorAction SilentlyContinue; if($p -and $p.MainWindowTitle){{ $ws=New-Object -ComObject WScript.Shell; $null=$ws.AppActivate($p.Id); @{{ok=$true;pid=$p.Id;title=$p.MainWindowTitle}} | ConvertTo-Json -Compress }} else {{ @{{ok=$false;error='window not found'}} | ConvertTo-Json -Compress }}",
            pid
        )
    } else {
        let safe = title.unwrap_or_default().replace("'", "''");
        format!(
            "$p=Get-Process | Where-Object {{$_.MainWindowTitle -like '*{}*'}} | Select-Object -First 1; if($p){{ $ws=New-Object -ComObject WScript.Shell; $null=$ws.AppActivate($p.Id); @{{ok=$true;pid=$p.Id;title=$p.MainWindowTitle}} | ConvertTo-Json -Compress }} else {{ @{{ok=$false;error='window not found'}} | ConvertTo-Json -Compress }}",
            safe
        )
    };
    let out = run_powershell(&script)?;
    let v: Value = serde_json::from_str(&out).map_err(|e| ("EXECUTION_FAILED".to_string(), format!("Unexpected focus_window result: {e}")))?;
    if v.get("ok").and_then(|x| x.as_bool()) == Some(true) {
        Ok(v)
    } else {
        Err(("TARGET_NOT_FOUND".to_string(), v.get("error").and_then(|x| x.as_str()).unwrap_or("window not found").to_string()))
    }
}

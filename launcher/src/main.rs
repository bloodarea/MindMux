// MindMux 薄启动器（参考 TermDeck 的 cmd/launcher）。
//
// 职责固定：
//   1. 定位自己所在目录 root，启动 root\app\MindMuxApp.exe（不传业务逻辑参数）。
//   2. 等待界面程序退出；如果 %LOCALAPPDATA%\MindMux\updates\pending.json 存在且 apply=true，
//      则备份并替换 root\app、root\bridge、root\adapters、root\version.json，启动新版本，
//      并在 20 秒内用 updates\applied.json（新桥接服务启动后写入）核对版本。
//   3. 校验失败/超时则杀掉新进程、用 *.prev 回滚、写 updates\last-error.json，再启动旧版本。
//   4. 只换 app/bridge/adapters/version.json；绝不碰根目录的 MindMux.exe（正在运行的自己）
//      和用户数据（%LOCALAPPDATA%\MindMux\profiles）。
//
// 安全边界：
//   * pending.json 来自本机桥接服务；staging 必须在 updates 根目录之内、不能是 reparse point 外逃。
//   * 包内 version.json 与 pending.version 必须一致；minLauncherVersion 高于本启动器契约版本直接拒绝。
//   * 任何一步失败都回滚到 *.prev 并最多重启旧版本，不会留下半套文件。

#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::fs;
use std::io;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::thread;
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

use serde::{Deserialize, Serialize};

/// 启动器与桥接服务之间的契约版本（不是产品版本）；只有 pending 格式/能力变化才递增。
const LAUNCHER_VERSION: &str = "0.1.0";

const PARTS: [&str; 4] = ["app", "bridge", "adapters", "version.json"];

#[derive(Debug, Deserialize, Default)]
#[serde(rename_all = "camelCase")]
struct Pending {
    #[serde(default)]
    apply: bool,
    #[serde(default)]
    version: String,
    #[serde(default)]
    min_launcher_version: String,
    #[serde(default)]
    staging: String,
    #[serde(default)]
    package_sha256: String,
}

#[derive(Debug, Serialize)]
struct AppliedRecord<'a> {
    version: &'a str,
    at: String,
}

#[derive(Debug, Serialize)]
#[serde(rename_all = "camelCase")]
struct LastError {
    stage: &'static str,
    reason: String,
    error: String,
    time: String,
}

fn now_iso() -> String {
    // 不引入 chrono：用 UNIX 秒拼一个 UTC 标记，足够给 last-error / applied 做时间索引。
    let secs = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs())
        .unwrap_or(0);
    secs.to_string()
}

fn read_json<T: serde::de::DeserializeOwned>(path: &Path) -> Option<T> {
    let text = fs::read_to_string(path).ok()?;
    serde_json::from_str(&text).ok()
}

fn write_json<T: Serialize>(path: &Path, value: &T) -> io::Result<()> {
    let tmp = path.with_extension("json.tmp");
    let text = serde_json::to_string_pretty(value).map_err(io::Error::other)?;
    fs::write(&tmp, text)?;
    fs::rename(&tmp, path)
}

fn fail(message: &str) -> ! {
    // 启动器无控制台；把错误写到 stderr（被父进程继承时可见）后退出。
    eprintln!("[MindMux launcher] {message}");
    std::process::exit(1);
}

fn updates_dir() -> Option<PathBuf> {
    if let Ok(value) = std::env::var("MINDMUX_UPDATE_DIR") {
        if !value.trim().is_empty() {
            return Some(PathBuf::from(value));
        }
    }
    let base = std::env::var("LOCALAPPDATA")
        .or_else(|_| std::env::var("USERPROFILE"))
        .ok()?;
    Some(PathBuf::from(base).join("MindMux").join("updates"))
}

fn app_path(root: &Path) -> PathBuf {
    root.join("app").join("MindMuxApp.exe")
}

fn start_app(root: &Path) -> io::Result<Child> {
    let exe = app_path(root);
    if !exe.is_file() {
        return Err(io::Error::new(
            io::ErrorKind::NotFound,
            format!("找不到界面程序：{}", exe.display()),
        ));
    }
    let mut cmd = Command::new(&exe);
    cmd.current_dir(root)
        .env("MINDMUX_INSTALL_DIR", root)
        .env("MINDMUX_LAUNCHER_VERSION", LAUNCHER_VERSION);
    #[cfg(target_os = "windows")]
    {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(0x0800_0000); // CREATE_NO_WINDOW，避免控制台窗口
    }
    cmd.stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::null());
    cmd.spawn()
}

fn copy_dir(from: &Path, to: &Path) -> io::Result<()> {
    fs::create_dir_all(to)?;
    for entry in fs::read_dir(from)? {
        let entry = entry?;
        let target = to.join(entry.file_name());
        if entry.file_type()?.is_dir() {
            copy_dir(&entry.path(), &target)?;
        } else {
            fs::copy(entry.path(), &target)?;
        }
    }
    Ok(())
}

fn remove_path(path: &Path) -> io::Result<()> {
    if path.is_dir() {
        fs::remove_dir_all(path)
    } else if path.exists() {
        fs::remove_file(path)
    } else {
        Ok(())
    }
}

fn copy_part(src: &Path, dst: &Path) -> io::Result<()> {
    if src.is_dir() {
        copy_dir(src, dst)
    } else {
        fs::copy(src, dst).map(|_| ())
    }
}

/// 上次替换被强行打断（断电/任务管理器）时：如果 app、bridge、adapters 任一缺失且有 .prev，整体回滚。
fn heal_interrupted(root: &Path, updates: &Path) {
    let app_missing = !root.join("app").join("MindMuxApp.exe").is_file();
    if app_missing && root.join("app.prev").exists() {
        for part in PARTS {
            let current = root.join(part);
            let prev = root.join(format!("{part}.prev"));
            if prev.exists() {
                let _ = remove_path(&current);
                let _ = fs::rename(&prev, &current);
            }
        }
        let _ = fs::remove_file(updates.join("pending.json"));
        let _ = write_json(
            &updates.join("last-error.json"),
            &LastError {
                stage: "heal",
                reason: "上次更新被中断，已恢复到原版本".into(),
                error: String::new(),
                time: now_iso(),
            },
        );
    }
}

fn validate_staging(root: &Path, updates: &Path, pending: &Pending) -> Result<PathBuf, String> {
    let staging_raw = pending.staging.trim();
    if staging_raw.is_empty() {
        return Err("更新缺少 staging 路径".into());
    }
    let staging = PathBuf::from(staging_raw);
    let staging = if staging.is_absolute() {
        staging
    } else {
        root.join(staging)
    };
    let staging = staging
        .canonicalize()
        .map_err(|e| format!("staging 不存在或无法访问：{e}"))?;
    let updates_canon = updates
        .canonicalize()
        .map_err(|e| format!("updates 目录不可访问：{e}"))?;
    if !staging.starts_with(&updates_canon) {
        return Err("staging 不在 updates 目录内，拒绝应用".into());
    }
    let manifest: serde_json::Value = read_json(&staging.join("version.json"))
        .ok_or_else(|| "更新包缺少可解析的 version.json".to_string())?;
    let product = manifest.get("product").and_then(|v| v.as_str()).unwrap_or("");
    let version = manifest.get("version").and_then(|v| v.as_str()).unwrap_or("");
    let platform = manifest.get("platform").and_then(|v| v.as_str()).unwrap_or("");
    if product != "MindMux" || platform != "windows-x64" || version != pending.version {
        return Err("更新包的 product/platform/version 与本机或待更新版本不一致".into());
    }
    for part in ["app", "bridge", "adapters", "version.json"] {
        if !staging.join(part).exists() {
            return Err(format!("更新包缺少组件：{part}"));
        }
    }
    if !staging.join("app").join("MindMuxApp.exe").is_file()
        || !staging.join("bridge").join("mindmux-bridge.exe").is_file()
    {
        return Err("更新包缺少 app\\MindMuxApp.exe 或 bridge\\mindmux-bridge.exe".into());
    }
    Ok(staging)
}

fn validate_pending(root: &Path, updates: &Path, pending: &Pending) -> Result<PathBuf, String> {
    if pending.version.trim().is_empty() {
        return Err("pending.version 为空".into());
    }
    let need = pending.min_launcher_version.trim();
    if !need.is_empty() && version_greater(need, LAUNCHER_VERSION) {
        return Err(format!(
            "该更新要求启动器 >= {need}（当前 {LAUNCHER_VERSION}），请下载完整安装包"
        ));
    }
    validate_staging(root, updates, pending)
}

/// 比较 x.y.z[-pre] 是否 left > right（只用于 minLauncherVersion 校验；与 Python 侧规则一致）。
fn version_greater(left: &str, right: &str) -> bool {
    let parse = |raw: &str| -> (Vec<i64>, Vec<String>) {
        let raw = raw.trim().trim_start_matches(['v', 'V']);
        let (core, pre) = match raw.split_once('-') {
            Some((c, p)) => (c, p.split('+').next().unwrap_or("")),
            None => (raw.split('+').next().unwrap_or(""), ""),
        };
        let nums = core
            .split('.')
            .map(|p| p.parse::<i64>().unwrap_or(0))
            .collect::<Vec<_>>();
        let pre = pre
            .split('.')
            .filter(|s| !s.is_empty())
            .map(|s| s.to_string())
            .collect::<Vec<_>>();
        (nums, pre)
    };
    let (a_nums, a_pre) = parse(left);
    let (b_nums, b_pre) = parse(right);
    for i in 0..a_nums.len().max(b_nums.len()) {
        let av = a_nums.get(i).copied().unwrap_or(0);
        let bv = b_nums.get(i).copied().unwrap_or(0);
        if av != bv {
            return av > bv;
        }
    }
    match (a_pre.is_empty(), b_pre.is_empty()) {
        (true, true) => false,
        (true, false) => true,
        (false, true) => false,
        (false, false) => a_pre.join(".") > b_pre.join("."),
    }
}

fn record_error(updates: &Path, stage: &'static str, error: &str) {
    let _ = write_json(
        &updates.join("last-error.json"),
        &LastError {
            stage,
            reason: String::new(),
            error: error.to_string(),
            time: now_iso(),
        },
    );
}

/// 应用 pending 更新。Ok(Some(child)) 表示已经启动了新版本或回滚后重启了旧版本；
/// Ok(None) 表示没有待更新（调用方应退出）；Err 表示连回滚都失败了。
fn apply_pending(root: &Path, updates: &Path) -> Result<Option<Child>, String> {
    let pending_path = updates.join("pending.json");
    let pending: Pending = match read_json(&pending_path) {
        Some(p) => p,
        None => return Ok(None),
    };
    if !pending.apply {
        return Ok(None);
    }
    let staging = match validate_pending(root, updates, &pending) {
        Ok(s) => s,
        Err(message) => {
            record_error(updates, "validate", &message);
            let _ = fs::remove_file(&pending_path);
            let child = start_app(root).map_err(|e| e.to_string())?;
            return Ok(Some(child));
        }
    };

    // 1) 备份现有组件
    for part in PARTS {
        let current = root.join(part);
        let prev = root.join(format!("{part}.prev"));
        let _ = remove_path(&prev);
        if current.exists() {
            fs::rename(&current, &prev).map_err(|e| format!("备份 {part} 失败：{e}"))?;
        }
    }
    // 2) 复制新组件
    let copy_result: Result<(), String> = (|| {
        for part in PARTS {
            copy_part(&staging.join(part), &root.join(part))
                .map_err(|e| format!("复制 {part} 失败：{e}"))?;
        }
        Ok(())
    })();

    if let Err(message) = copy_result {
        let _ = rollback(root);
        record_error(updates, "replace", &message);
        let _ = fs::remove_file(&pending_path);
        let child = start_app(root).map_err(|e| e.to_string())?;
        return Ok(Some(child));
    }

    // 3) 启动新版本并等待新桥接服务写 applied.json（最长 20 秒）
    let mut child = match start_app(root) {
        Ok(c) => c,
        Err(e) => {
            let _ = rollback(root);
            record_error(updates, "start", &format!("启动新版本失败：{e}"));
            let _ = fs::remove_file(&pending_path);
            let old = start_app(root).map_err(|er| er.to_string())?;
            return Ok(Some(old));
        }
    };
    let applied_path = updates.join("applied.json");
    let _ = fs::remove_file(&applied_path);
    let deadline = Instant::now() + Duration::from_secs(20);
    let mut verified = false;
    while Instant::now() < deadline {
        if let Some(exited) = child.try_wait().ok().flatten() {
            record_error(
                updates,
                "verify",
                &format!("新版本启动后提前退出（退出码 {:?}）", exited.code()),
            );
            break;
        }
        if let Some(applied) = read_json::<serde_json::Value>(&applied_path) {
            if applied.get("version").and_then(|v| v.as_str()) == Some(pending.version.as_str()) {
                verified = true;
                break;
            }
        }
        thread::sleep(Duration::from_millis(200));
    }

    if verified {
        let _ = fs::remove_file(&pending_path);
        let _ = fs::remove_file(&applied_path);
        let _ = fs::remove_file(updates.join("last-error.json"));
        return Ok(Some(child));
    }

    // 4) 校验失败：结束新进程并回滚
    let _ = child.kill();
    let _ = child.wait();
    if let Err(message) = rollback(root) {
        record_error(updates, "rollback", &message);
        let _ = fs::remove_file(&pending_path);
        return Err(message);
    }
    record_error(updates, "verify", "新版本未在时限内报告目标版本，已回滚");
    let _ = fs::remove_file(&pending_path);
    let _ = fs::remove_file(&applied_path);
    let old = start_app(root).map_err(|e| e.to_string())?;
    Ok(Some(old))
}

fn rollback(root: &Path) -> Result<(), String> {
    for part in PARTS {
        let current = root.join(part);
        let prev = root.join(format!("{part}.prev"));
        let _ = remove_path(&current);
        if prev.exists() {
            fs::rename(&prev, &current).map_err(|e| format!("回滚 {part} 失败：{e}"))?;
        }
    }
    Ok(())
}

fn main() {
    let root = match std::env::current_exe()
        .ok()
        .and_then(|p| p.parent().map(|d| d.to_path_buf()))
    {
        Some(dir) => dir,
        None => fail("无法定位启动器目录"),
    };
    let updates = match updates_dir() {
        Some(dir) => dir,
        None => fail("无法定位更新目录（LOCALAPPDATA 未设置）"),
    };
    let _ = fs::create_dir_all(&updates);
    heal_interrupted(&root, &updates);

    let mut child = match start_app(&root) {
        Ok(c) => c,
        Err(e) => fail(&format!("启动 MindMuxApp 失败：{e}")),
    };
    loop {
        let code = match child.wait() {
            Ok(status) => status.code().unwrap_or(1),
            Err(_) => 1,
        };
        match apply_pending(&root, &updates) {
            Ok(Some(next)) => {
                child = next;
            }
            Ok(None) => std::process::exit(code),
            Err(message) => {
                record_error(&updates, "fatal", &message);
                fail(&message);
            }
        }
    }
}

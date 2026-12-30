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
use std::io::{self, Write};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::thread;
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

use serde::{Deserialize, Serialize};

/// 启动器与桥接服务之间的契约版本（不是产品版本）；只有 pending 格式/能力变化才递增。
const LAUNCHER_VERSION: &str = "0.1.0";

const PARTS: [&str; 4] = ["app", "bridge", "adapters", "version.json"];

/// 更新事务日志：记录正在进行到哪一步，供断电/强杀后下次启动恢复。
const JOURNAL: &str = "update-journal.json";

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
    #[serde(default)]
    transaction_id: String,
    #[serde(default)]
    task_id: String,
}

#[derive(Debug, Serialize, Deserialize, Default)]
#[serde(rename_all = "camelCase")]
struct Journal {
    /// backing_up | installing | verifying | committed
    #[serde(default)]
    phase: String,
    #[serde(default)]
    version: String,
    #[serde(default)]
    transaction_id: String,
    #[serde(default)]
    task_id: String,
    #[serde(default)]
    backed_up: Vec<String>,
}

impl From<&Pending> for Journal {
    fn from(pending: &Pending) -> Self {
        Self {
            version: pending.version.clone(),
            transaction_id: pending.transaction_id.clone(),
            task_id: pending.task_id.clone(),
            ..Self::default()
        }
    }
}

#[derive(Debug, Serialize)]
#[serde(rename_all = "camelCase")]
struct LastError {
    task_id: String,
    transaction_id: String,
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

fn journal_path(updates: &Path) -> PathBuf {
    updates.join(JOURNAL)
}

fn read_journal(updates: &Path) -> Option<Journal> {
    read_json(&journal_path(updates))
}

// 启动器进程共用一把系统锁，防止另一个启动器将活跃事务误判成中断并回滚。
fn launcher_lock(updates: &Path) -> io::Result<fs::File> {
    let mut options = fs::File::options();
    #[cfg(target_os = "windows")]
    {
        use std::os::windows::fs::OpenOptionsExt;
        options.share_mode(0);
    }
    options
        .create(true)
        .truncate(false)
        .read(true)
        .write(true)
        .open(updates.join("launcher.lock"))
}

// 事务日志在提交后会删除。另存有限的阶段记录，供新桥接服务按 taskId 查询。
fn log_event(updates: &Path, journal: &Journal, phase: &str, stage: &str) -> io::Result<()> {
    let path = updates.join("launcher-events.jsonl");
    let state = match phase {
        "validating" | "backing_up" | "installing" | "verifying" => "running",
        "committed" => "succeeded",
        _ => "failed",
    };
    let event = serde_json::json!({
        "source": "launcher",
        "state": state,
        "taskId": journal.task_id,
        "transactionId": journal.transaction_id,
        "version": journal.version,
        "pid": std::process::id(),
        "time": SystemTime::now().duration_since(UNIX_EPOCH).unwrap_or_default().as_secs_f64(),
        "phase": phase,
        "stage": stage,
    });
    let line = format!("{event}\n");
    if path.metadata().map_or(0, |m| m.len()) + line.len() as u64 > 512 * 1024 {
        fs::rename(&path, updates.join("launcher-events.previous.jsonl"))?;
    }
    fs::File::options()
        .append(true)
        .create(true)
        .open(path)?
        .write_all(line.as_bytes())
}

fn write_journal(updates: &Path, journal: &Journal) {
    let _ = write_json(&journal_path(updates), journal);
    let stage = match journal.phase.as_str() {
        "backing_up" if journal.backed_up.is_empty() => "正在备份原版本",
        "installing" => "正在安装更新组件",
        "verifying" => "正在验证新版本启动状态",
        "committed" => "更新已完成",
        _ => return,
    };
    let _ = log_event(updates, journal, &journal.phase, stage);
}

fn clear_journal(updates: &Path) {
    let _ = fs::remove_file(journal_path(updates));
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
    cmd.stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null());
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

/// 上次替换被强行打断（断电/任务管理器/崩溃）时恢复。
///
/// 判定依据不再只看 app 是否存在，而是三选一：
///   * 存在未到 committed 的事务日志（正在备份/安装/校验）；
///   * 主程序缺失；
///   * 有 .prev 备份且任一组件缺失（旧版本没有日志时的兜底）。
///
/// 满足任一条件即按 .prev 整体回滚，避免出现「app 在、bridge/adapters 缺一半」的半套安装。
fn heal_interrupted(root: &Path, updates: &Path) {
    let journal = read_journal(updates);
    let incomplete = journal
        .as_ref()
        .map(|j| !j.version.is_empty() && j.phase != "committed")
        .unwrap_or(false);
    let app_missing = !app_path(root).is_file();
    let prev_exists = PARTS
        .iter()
        .any(|part| root.join(format!("{part}.prev")).exists());
    let parts_missing = PARTS.iter().any(|part| !root.join(part).exists());

    if !(incomplete || app_missing || (prev_exists && parts_missing)) {
        return;
    }

    let trace = journal.unwrap_or_else(|| {
        Journal::from(&read_json::<Pending>(&updates.join("pending.json")).unwrap_or_default())
    });
    match rollback(root) {
        Ok(()) => {
            let _ = log_event(updates, &trace, "healed", "上次更新被中断，已恢复到原版本");
            clear_journal(updates);
            let _ = fs::remove_file(updates.join("pending.json"));
            let _ = write_json(
                &updates.join("last-error.json"),
                &LastError {
                    task_id: trace.task_id,
                    transaction_id: trace.transaction_id,
                    stage: "heal",
                    reason: "上次更新被中断，已恢复到原版本".into(),
                    error: String::new(),
                    time: now_iso(),
                },
            );
        }
        Err(message) => {
            // 回滚失败：保留 .prev 与事务日志，下次启动继续尝试，绝不清掉唯一的可用备份。
            record_error(
                updates,
                &trace,
                "heal",
                &format!("上次更新被中断且自动恢复失败：{message}"),
            );
        }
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
    let product = manifest
        .get("product")
        .and_then(|v| v.as_str())
        .unwrap_or("");
    let version = manifest
        .get("version")
        .and_then(|v| v.as_str())
        .unwrap_or("");
    let platform = manifest
        .get("platform")
        .and_then(|v| v.as_str())
        .unwrap_or("");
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

fn record_error(updates: &Path, journal: &Journal, stage: &'static str, error: &str) {
    let message = match stage {
        "validate" => "更新包验证失败",
        "backup" => "备份失败，已恢复原版本",
        "replace" => "安装失败，已恢复原版本",
        "start" => "新版本启动失败，已恢复原版本",
        "verify" => "新版本验证失败，已恢复原版本",
        "rollback" => "更新失败，回滚未完成",
        "heal" => "自动恢复失败",
        _ => "更新失败",
    };
    let _ = log_event(updates, journal, stage, message);
    let _ = write_json(
        &updates.join("last-error.json"),
        &LastError {
            task_id: journal.task_id.clone(),
            transaction_id: journal.transaction_id.clone(),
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
    let mut journal = Journal::from(&pending);
    let _ = log_event(updates, &journal, "validating", "正在验证待安装的更新包");
    let staging = match validate_pending(root, updates, &pending) {
        Ok(s) => s,
        Err(message) => {
            record_error(updates, &journal, "validate", &message);
            let _ = fs::remove_file(&pending_path);
            let child = start_app(root).map_err(|e| e.to_string())?;
            return Ok(Some(child));
        }
    };

    // 1) 备份现有组件：先落事务日志，再逐项备份；任一步失败立即按已备份项恢复。
    journal.phase = "backing_up".into();
    write_journal(updates, &journal);
    for part in PARTS {
        let current = root.join(part);
        let prev = root.join(format!("{part}.prev"));
        let _ = remove_path(&prev);
        if current.exists() {
            if let Err(error) = fs::rename(&current, &prev) {
                let message = format!("备份 {part} 失败：{error}");
                return match rollback(root) {
                    Ok(()) => {
                        clear_journal(updates);
                        record_error(updates, &journal, "backup", &message);
                        let _ = fs::remove_file(&pending_path);
                        let child = start_app(root).map_err(|e| e.to_string())?;
                        Ok(Some(child))
                    }
                    Err(rb) => {
                        record_error(
                            updates,
                            &journal,
                            "rollback",
                            &format!("{message}；回滚也失败：{rb}"),
                        );
                        Err(format!("{message}；回滚失败：{rb}"))
                    }
                };
            }
            journal.backed_up.push(part.to_string());
            write_journal(updates, &journal);
        }
    }

    // 2) 复制新组件
    journal.phase = "installing".into();
    write_journal(updates, &journal);
    let copy_result: Result<(), String> = (|| {
        for part in PARTS {
            copy_part(&staging.join(part), &root.join(part))
                .map_err(|e| format!("复制 {part} 失败：{e}"))?;
        }
        Ok(())
    })();

    if let Err(message) = copy_result {
        return match rollback(root) {
            Ok(()) => {
                clear_journal(updates);
                record_error(updates, &journal, "replace", &message);
                let _ = fs::remove_file(&pending_path);
                let child = start_app(root).map_err(|e| e.to_string())?;
                Ok(Some(child))
            }
            Err(rb) => {
                record_error(
                    updates,
                    &journal,
                    "rollback",
                    &format!("{message}；回滚也失败：{rb}"),
                );
                Err(format!("{message}；回滚失败：{rb}"))
            }
        };
    }

    // 3) 启动新版本并等待新桥接服务写 applied.json（最长 20 秒）。
    //    先清旧标记再启动，避免新进程写得太快、标记又被我们删掉（时序竞争）。
    let applied_path = updates.join("applied.json");
    let _ = fs::remove_file(&applied_path);
    journal.phase = "verifying".into();
    write_journal(updates, &journal);

    let mut child = match start_app(root) {
        Ok(c) => c,
        Err(e) => {
            let message = format!("启动新版本失败：{e}");
            return match rollback(root) {
                Ok(()) => {
                    clear_journal(updates);
                    record_error(updates, &journal, "start", &message);
                    let _ = fs::remove_file(&pending_path);
                    let old = start_app(root).map_err(|er| er.to_string())?;
                    Ok(Some(old))
                }
                Err(rb) => {
                    record_error(
                        updates,
                        &journal,
                        "rollback",
                        &format!("{message}；回滚也失败：{rb}"),
                    );
                    Err(format!("{message}；回滚失败：{rb}"))
                }
            };
        }
    };
    let deadline = Instant::now() + Duration::from_secs(20);
    let mut verified = false;
    let mut verify_error = String::from("新版本未在时限内报告目标版本，已回滚");
    while Instant::now() < deadline {
        if let Some(exited) = child.try_wait().ok().flatten() {
            verify_error = format!("新版本启动后提前退出（退出码 {:?}），已回滚", exited.code());
            break;
        }
        if let Some(applied) = read_json::<serde_json::Value>(&applied_path) {
            if matches_applied(&pending, &applied) {
                verified = true;
                break;
            }
        }
        thread::sleep(Duration::from_millis(200));
    }

    if verified {
        journal.phase = "committed".into();
        write_journal(updates, &journal);
        clear_journal(updates);
        let _ = fs::remove_file(&pending_path);
        let _ = fs::remove_file(&applied_path);
        let _ = fs::remove_file(updates.join("last-error.json"));
        // 已确认新版本可用，清理备份目录，避免占用空间与后续误判。
        for part in PARTS {
            let _ = remove_path(&root.join(format!("{part}.prev")));
        }
        return Ok(Some(child));
    }

    // 4) 校验失败：结束新进程并回滚
    let _ = child.kill();
    let _ = child.wait();
    match rollback(root) {
        Ok(()) => {
            clear_journal(updates);
            record_error(updates, &journal, "verify", &verify_error);
            let _ = fs::remove_file(&pending_path);
            let _ = fs::remove_file(&applied_path);
            let old = start_app(root).map_err(|e| e.to_string())?;
            Ok(Some(old))
        }
        Err(message) => {
            record_error(updates, &journal, "rollback", &message);
            // 保留 .prev 与事务日志：下次启动由 heal_interrupted 继续恢复。
            Err(message)
        }
    }
}

fn matches_applied(pending: &Pending, applied: &serde_json::Value) -> bool {
    // 旧桥接服务只回传版本及包摘要。新任务必须与原交接和事务完全匹配。
    let field = |name: &str| {
        applied
            .get(name)
            .and_then(|value| value.as_str())
            .unwrap_or("")
    };
    field("version") == pending.version
        && (pending.package_sha256.is_empty() || field("packageSha256") == pending.package_sha256)
        && (pending.task_id.is_empty()
            || (field("taskId") == pending.task_id
                && field("transactionId") == pending.transaction_id))
}

/// 从 .prev 恢复。只处理确实有 .prev 的组件，绝不删除尚无备份的现有组件，
/// 因此部分备份后失败调用它也不会把还在的旧组件删掉。返回每个失败项。
fn rollback(root: &Path) -> Result<(), String> {
    let mut errors: Vec<String> = Vec::new();
    for part in PARTS {
        let current = root.join(part);
        let prev = root.join(format!("{part}.prev"));
        if !prev.exists() {
            continue;
        }
        if let Err(e) = remove_path(&current) {
            errors.push(format!("清理不完整的新 {part} 失败：{e}"));
            continue;
        }
        if let Err(e) = fs::rename(&prev, &current) {
            errors.push(format!("恢复 {part} 失败：{e}"));
        }
    }
    if errors.is_empty() {
        Ok(())
    } else {
        Err(errors.join("；"))
    }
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
    {
        let _lock =
            launcher_lock(&updates).unwrap_or_else(|e| fail(&format!("无法锁定更新目录：{e}")));
        heal_interrupted(&root, &updates);
    }

    let mut child = match start_app(&root) {
        Ok(c) => c,
        Err(e) => fail(&format!("启动 MindMuxApp 失败：{e}")),
    };
    loop {
        let code = match child.wait() {
            Ok(status) => status.code().unwrap_or(1),
            Err(_) => 1,
        };
        let _lock =
            launcher_lock(&updates).unwrap_or_else(|e| fail(&format!("无法锁定更新目录：{e}")));
        match apply_pending(&root, &updates) {
            Ok(Some(next)) => {
                child = next;
            }
            Ok(None) => std::process::exit(code),
            Err(message) => fail(&message),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn verify_requires_matching_handoff_and_supports_legacy_updates() {
        let mut pending = Pending {
            version: "2.0.0".into(),
            task_id: "apply".into(),
            transaction_id: "tx".into(),
            package_sha256: "digest".into(),
            ..Pending::default()
        };
        let mut applied = serde_json::json!({"version":"2.0.0", "packageSha256":"digest"});
        assert!(!matches_applied(&pending, &applied));
        applied["taskId"] = "apply".into();
        applied["transactionId"] = "stale".into();
        assert!(!matches_applied(&pending, &applied));
        applied["transactionId"] = "tx".into();
        assert!(matches_applied(&pending, &applied));
        pending.task_id.clear();
        let legacy = serde_json::json!({"version":"2.0.0", "packageSha256":"digest"});
        assert!(matches_applied(&pending, &legacy));
    }

    #[test]
    fn interrupted_install_keeps_trace_after_recovery() {
        let root = std::env::temp_dir().join(format!("mindmux-trace-{}", std::process::id()));
        fs::create_dir(&root).unwrap();
        let updates = root.join("updates");
        fs::create_dir(&updates).unwrap();
        let lock = launcher_lock(&updates).unwrap();
        #[cfg(target_os = "windows")]
        assert!(launcher_lock(&updates).is_err());
        let pending: Pending = serde_json::from_value(serde_json::json!({
            "taskId":"apply", "transactionId":"tx", "version":"2.0.0"
        }))
        .unwrap();
        let mut journal = Journal::from(&pending);
        journal.phase = "installing".into();
        let path = updates.join("launcher-events.jsonl");
        fs::write(&path, vec![b' '; 512 * 1024]).unwrap();
        write_journal(&updates, &journal);
        assert!(updates.join("launcher-events.previous.jsonl").is_file());
        heal_interrupted(&root, &updates);
        assert!(read_journal(&updates).is_none());
        let error = read_json::<serde_json::Value>(&updates.join("last-error.json")).unwrap();
        assert_eq!(error["taskId"], "apply");
        assert_eq!(error["transactionId"], "tx");
        let log = fs::read_to_string(updates.join("launcher-events.jsonl")).unwrap();
        let events: Vec<serde_json::Value> = log
            .lines()
            .map(|line| serde_json::from_str(line).unwrap())
            .collect();
        assert_eq!(events[0]["phase"], "installing");
        assert_eq!(events[1]["phase"], "healed");
        assert_eq!(events[1]["taskId"], "apply");
        assert_eq!(events[1]["state"], "failed");
        drop(lock);
        fs::remove_dir_all(root).unwrap();
    }
}

// Prevents an extra console window on Windows in release.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::io::{Read, Write};
use std::net::{TcpListener, TcpStream};
use std::process::{Child, Command, Stdio};
use std::sync::atomic::{AtomicBool, AtomicU16, AtomicU32, Ordering};
use std::sync::Mutex;
use std::time::{Duration, Instant};

use serde_json::Value;

/// Python 桥接服务监听的本地端口（setup 里选定后写入；0 表示尚未启动）。
static BRIDGE_PORT: AtomicU16 = AtomicU16::new(0);
/// 桥接服务子进程，退出时结束它，避免残留。
static BRIDGE_CHILD: Mutex<Option<Child>> = Mutex::new(None);
/// 应用正常退出时置位，避免守护线程把桥接服务又拉起来。
static BRIDGE_STOPPING: AtomicBool = AtomicBool::new(false);
static BRIDGE_RESTARTS: AtomicU32 = AtomicU32::new(0);
const BRIDGE_MAX_RESTARTS: u32 = 5;

fn pick_free_port() -> u16 {
    TcpListener::bind("127.0.0.1:0")
        .ok()
        .and_then(|listener| listener.local_addr().ok())
        .map(|addr| addr.port())
        .unwrap_or(17890)
}

fn spawn_bridge(port: u16) -> Result<Child, String> {
    let exe_dir = std::env::current_exe()
        .ok()
        .and_then(|path| path.parent().map(|dir| dir.to_path_buf()));

    #[cfg(debug_assertions)]
    let mut command = {
        // 开发（tauri dev）直接跑源码里的 Python 桥接服务
        let script = std::path::Path::new(env!("CARGO_MANIFEST_DIR"))
            .join("..")
            .join("src")
            .join("web_bridge.py");
        let mut cmd = Command::new("python");
        cmd.arg("-u").arg(script);
        cmd
    };

    #[cfg(not(debug_assertions))]
    let mut command = {
        // 分发形态：MindMux.exe（启动器）→ app\MindMuxApp.exe（本程序）→ 根目录 bridge\
        let dir = exe_dir
            .as_ref()
            .ok_or_else(|| "无法定位程序所在目录".to_string())?;
        let root = dir
            .parent()
            .ok_or_else(|| "无法定位安装根目录".to_string())?;
        let bridge = root.join("bridge").join("mindmux-bridge.exe");
        if !bridge.is_file() {
            return Err(format!("找不到桥接服务：{}", bridge.display()));
        }
        Command::new(bridge)
    };

    command.arg("--port").arg(port.to_string());
    #[cfg(not(debug_assertions))]
    if let Some(dir) = &exe_dir {
        // 分发形态：安装根目录 = app\ 的上一级
        if let Some(root) = dir.parent() {
            let adapters = root.join("adapters");
            if adapters.is_dir() {
                command.env("MINDMUX_ADAPTERS_DIR", adapters);
            }
            command.env("MINDMUX_INSTALL_DIR", root);
        }
    }
    #[cfg(debug_assertions)]
    if let Some(dir) = &exe_dir {
        let adapters = dir.join("adapters");
        if adapters.is_dir() {
            command.env("MINDMUX_ADAPTERS_DIR", adapters);
        }
    }
    command.stdin(Stdio::null());
    #[cfg(debug_assertions)]
    {
        command.stdout(Stdio::null());
        command.stderr(Stdio::inherit());
    }
    #[cfg(not(debug_assertions))]
    {
        command.stdout(Stdio::null());
        command.stderr(Stdio::null());
    }
    #[cfg(target_os = "windows")]
    {
        use std::os::windows::process::CommandExt;
        // CREATE_NO_WINDOW：不弹控制台窗口
        command.creation_flags(0x0800_0000);
    }

    command
        .spawn()
        .map_err(|error| format!("启动桥接服务失败：{error}"))
}

/// 启动桥接服务并记录端口/句柄（初始启动与自动重启共用）。
fn launch_bridge() -> Result<(), String> {
    let port = pick_free_port();
    let child = spawn_bridge(port)?;
    if let Ok(mut guard) = BRIDGE_CHILD.lock() {
        *guard = Some(child);
    }
    BRIDGE_PORT.store(port, Ordering::SeqCst);
    Ok(())
}

/// 桥接服务守护线程：监测子进程是否意外退出，按递增等待有限次重启。
/// 桥接是整个工作台的强依赖，不能等用户点操作才发现它已经没了。
fn start_supervisor() {
    std::thread::spawn(|| loop {
        std::thread::sleep(Duration::from_millis(500));
        if BRIDGE_STOPPING.load(Ordering::SeqCst) {
            return;
        }
        let exited = {
            let mut guard = match BRIDGE_CHILD.lock() {
                Ok(guard) => guard,
                Err(_) => return,
            };
            match guard.as_mut() {
                Some(child) => matches!(child.try_wait(), Ok(Some(_))),
                None => true,
            }
        };
        if !exited {
            continue;
        }
        if let Ok(mut guard) = BRIDGE_CHILD.lock() {
            *guard = None;
        }
        BRIDGE_PORT.store(0, Ordering::SeqCst);

        let mut restarted = false;
        for attempt in 1..=BRIDGE_MAX_RESTARTS {
            if BRIDGE_STOPPING.load(Ordering::SeqCst) {
                return;
            }
            std::thread::sleep(Duration::from_millis(300 * u64::from(attempt)));
            match launch_bridge() {
                Ok(()) => {
                    BRIDGE_RESTARTS.fetch_add(1, Ordering::SeqCst);
                    restarted = true;
                    break;
                }
                Err(error) => {
                    eprintln!("[MindMux] 重启桥接服务失败（第 {attempt} 次）：{error}")
                }
            }
        }
        if !restarted {
            eprintln!("[MindMux] 桥接服务多次重启失败，后续请求会返回明确错误");
            // 避免失败时高频重试刷屏，下一轮再试。
            std::thread::sleep(Duration::from_secs(5));
        }
    });
}

/// 极简本机 HTTP 客户端：只连 127.0.0.1，请求 JSON，读取 JSON 响应。
fn http_request(port: u16, method: &str, path: &str, body: Option<Value>) -> Result<Value, String> {
    let addr = format!("127.0.0.1:{port}");
    let body_text = body.map(|value| value.to_string()).unwrap_or_default();
    let deadline = Instant::now() + Duration::from_secs(12);

    // 桥接服务刚启动时可能还没监听，短暂重试
    let mut stream = loop {
        match TcpStream::connect_timeout(
            &addr
                .parse()
                .map_err(|error| format!("无效地址：{error}"))?,
            Duration::from_millis(300),
        ) {
            Ok(stream) => break stream,
            Err(error) => {
                if Instant::now() >= deadline {
                    return Err(format!("连接本地桥接服务超时：{error}"));
                }
                std::thread::sleep(Duration::from_millis(120));
            }
        }
    };

    // 任务提交和轮询只等待本地数据库。兼容旧版同步调用的 135s 执行预算。
    let timeout = if path == "/api/tasks" || path.starts_with("/api/tasks/") {
        12
    } else {
        180
    };
    let _ = stream.set_read_timeout(Some(Duration::from_secs(timeout)));
    let request = format!(
        "{method} {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nConnection: close\r\nAccept: application/json\r\nContent-Type: application/json\r\nContent-Length: {}\r\n\r\n{body_text}",
        body_text.len(),
    );
    stream
        .write_all(request.as_bytes())
        .map_err(|error| format!("写入桥接请求失败：{error}"))?;

    let mut buffer = Vec::new();
    stream
        .read_to_end(&mut buffer)
        .map_err(|error| format!("读取桥接响应失败：{error}"))?;
    let split = buffer
        .windows(4)
        .position(|window| window == b"\r\n\r\n")
        .ok_or_else(|| "桥接服务返回了无法识别的响应".to_string())?;
    let head = String::from_utf8_lossy(&buffer[..split]);
    let status_line = head.lines().next().unwrap_or("");
    let status: u16 = status_line
        .split_whitespace()
        .nth(1)
        .and_then(|part| part.parse().ok())
        .unwrap_or(0);
    let payload: Value = serde_json::from_slice(&buffer[split + 4..])
        .map_err(|error| format!("解析桥接响应失败：{error}"))?;
    if status >= 400 {
        return Err(format!("桥接服务返回 HTTP {status}：{payload}"));
    }
    Ok(payload)
}

/// 前端统一入口：把 UI 的请求转发给本机 Python 桥接服务（只允许 /api/ 下的路径）。
///
/// 用 async + spawn_blocking：桥接刚启动时的连接重试（最长约 12s）和 PowerShell
/// 调用（最长约 75s）都在阻塞线程池里等，Tauri 主线程 / 窗口不会“未响应”。
#[tauri::command]
async fn api_request(
    method: String,
    path: String,
    body: Option<Value>,
) -> Result<Value, String> {
    if !path.starts_with("/api/") {
        return Err("非法的 API 路径".to_string());
    }
    let method = method.to_uppercase();
    if !matches!(method.as_str(), "GET" | "POST" | "PATCH" | "DELETE") {
        return Err(format!("不支持的请求方法：{method}"));
    }

    tauri::async_runtime::spawn_blocking(move || {
        let wait_deadline = Instant::now() + Duration::from_secs(12);
        loop {
            let port = BRIDGE_PORT.load(Ordering::SeqCst);
            if port != 0 {
                return http_request(port, &method, &path, body);
            }
            if Instant::now() >= wait_deadline {
                return Err("桥接服务尚未就绪".to_string());
            }
            std::thread::sleep(Duration::from_millis(100));
        }
    })
    .await
    .map_err(|error| format!("后台请求线程失败：{error}"))?
}

fn stop_bridge() {
    if let Ok(mut guard) = BRIDGE_CHILD.lock() {
        if let Some(mut child) = guard.take() {
            let _ = child.kill();
            let _ = child.wait();
        }
    }
}

fn main() {
    let app = tauri::Builder::default()
        .invoke_handler(tauri::generate_handler![api_request])
        .setup(|_app| {
            if let Err(error) = launch_bridge() {
                eprintln!("[MindMux] {error}");
            }
            start_supervisor();
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("构建 MindMux 窗口失败");

    app.run(|_app_handle, event| {
        if matches!(event, tauri::RunEvent::Exit) {
            BRIDGE_STOPPING.store(true, Ordering::SeqCst);
            stop_bridge();
        }
    });
}

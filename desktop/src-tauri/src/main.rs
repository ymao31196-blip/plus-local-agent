#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod launch;
mod manager_bridge;
mod signed_updates;

use serde_json::{json, Value};
use std::{process::Command, sync::Mutex};
use std::os::windows::process::CommandExt;
use manager_bridge::{Bridge, StopSignal};
use tauri::{Emitter, Manager, State, menu::{Menu, MenuItem}, tray::{TrayIconBuilder, TrayIconEvent, MouseButton, MouseButtonState}};
struct Backend(Mutex<Bridge>, StopSignal);

#[derive(Clone, Copy)]
enum StartSource { Desktop, LocalOnly, Login }

fn remote_is_configured(status: &Value) -> bool {
    status["config"]["connection_pending"] != true
        && status["config"]["credential_saved"] == true
        && status["config"]["tunnel_id"].as_str().is_some_and(|id| !id.is_empty())
}

fn launch_desktop(
    app: &tauri::AppHandle, permit: launch::Launch, source: StartSource,
) -> Result<Value, String> {
    if signed_updates::is_installing() || !permit.advance("checking") {
        return Ok(json!({"outcome": "cancelled"}));
    }
    let state = app.state::<Backend>();
    // One private management stream, shared by the window, tray and login
    // entrypoints. Stop, exit and update can invalidate further stages without
    // waiting for this lock; they do not claim to interrupt an in-flight RPC.
    let mut bridge = state.0.lock().map_err(|_| "Manager lock unavailable")?;
    if !permit.advance("checking") {
        return Ok(json!({"outcome": "cancelled"}));
    }
    let mut status = bridge.call("status", json!({}))?;
    if matches!(source, StartSource::Login) && status["config"]["autostart"] != true {
        return Ok(json!({"outcome": "login_disabled"}));
    }
    if matches!(source, StartSource::Desktop) && !remote_is_configured(&status) {
        return Ok(json!({"outcome": "needs_config"}));
    }
    if status["runtime"] != "ready" {
        if !permit.advance("local") {
            return Ok(json!({"outcome": "cancelled"}));
        }
        status = bridge.call("start", json!({}))?;
    }
    if !permit.advance("checking") {
        return Ok(json!({"outcome": "cancelled"}));
    }
    if status["runtime"] != "ready" {
        return Ok(json!({"outcome": "local_waiting"}));
    }
    if matches!(source, StartSource::LocalOnly) || !remote_is_configured(&status) {
        return Ok(json!({"outcome": "local_only"}));
    }
    if status["tunnel"] == "stopped" || status["tunnel"] == "exited" {
        if signed_updates::is_installing() || !permit.advance("remote") {
            return Ok(json!({"outcome": "cancelled"}));
        }
        match bridge.call("connect", json!({})) {
            Ok(result) => status = result,
            Err(message) => {
                if !permit.advance("reported") {
                    return Ok(json!({"outcome": "cancelled"}));
                }
                let outcome = if manager_bridge::transport_uncertain(&message) { "launch_unconfirmed" } else { "remote_failed" };
                return Ok(json!({"outcome": outcome, "message": message}));
            }
        }
    }
    if !permit.advance("reported") {
        return Ok(json!({"outcome": "cancelled"}));
    }
    // A live Tunnel process alone is not evidence of a successful poll;
    // even a verified Tunnel does not establish ChatGPT account permission.
    let outcome = if status["runtime"] != "ready" {
        "local_waiting"
    } else {
        match status["tunnel"].as_str() {
            Some("ready") => "connected",
            Some("disconnected" | "exited" | "stopped") => "remote_failed",
            _ => "remote_waiting",
        }
    };
    Ok(json!({"outcome":outcome}))
}

#[tauri::command]
async fn desktop_start(app: tauri::AppHandle, local_only: bool) -> Result<Value, String> {
    if signed_updates::is_installing() {
        return Err("Signed update in progress; management changes are temporarily disabled".into());
    }
    let Some(permit) = app.state::<launch::Lifecycle>().begin() else {
        return Ok(json!({"outcome":"busy"}));
    };
    let source = if local_only { StartSource::LocalOnly } else { StartSource::Desktop };
    tauri::async_runtime::spawn_blocking(move || launch_desktop(&app, permit, source))
        .await.map_err(|e| e.to_string())?
}

#[tauri::command]
fn desktop_start_progress(state: State<'_, launch::Lifecycle>) -> Value {
    json!({"phase": state.phase()})
}

fn stop_desktop(app: &tauri::AppHandle, _interruption: launch::Interruption) -> Result<Value, String> {
    let backend = app.state::<Backend>();
    let mut bridge = backend.0.lock().map_err(|_| "Manager lock unavailable")?;
    if signed_updates::is_installing() {
        return Err("Signed update in progress; management changes are temporarily disabled".into());
    }
    bridge.stop(false)
}

#[tauri::command]
async fn desktop_stop(app: tauri::AppHandle) -> Result<Value, String> {
    if signed_updates::is_installing() { return Err("Signed update in progress; wait for the installer".into()); }
    let interruption = app.state::<launch::Lifecycle>().interrupt();
    let stop = app.state::<Backend>().1.begin();
    tauri::async_runtime::spawn_blocking(move || { let _stop = stop; stop_desktop(&app, interruption) })
        .await.map_err(|e| e.to_string())?
}

#[tauri::command]
fn quit_app(app: tauri::AppHandle) -> Result<(), String> {
    if signed_updates::is_installing() {
        return Err("Signed update in progress; wait for the installer".into());
    }
    app.state::<launch::Lifecycle>().close();
    app.exit(0);
    Ok(())
}

fn ensure_management_allowed(command: &str) -> Result<(), String> {
    if signed_updates::is_installing() && !matches!(command, "status" | "logs") {
        return Err("Signed update in progress; management changes are temporarily disabled".into());
    }
    Ok(())
}

#[tauri::command]
async fn manage(command: String, args: Value, app: tauri::AppHandle) -> Result<Value,String> {
    const ALLOWED: &[&str] = &["activity_recent","routing_guide_read","routing_guide_save","update_check","update_preflight","autostart_preference","status","web_api_token","web_api_test","pet_status","pet_action","configure","connection_save","credential","workspace_save","workspace_remove","program_permissions","verify","diagnose","logs","detect_legacy","provider_catalog","provider_import","provider_package","provider_bundle","provider_configuration","provider_details","provider_action","skill_action","provider_install","installation_status","skill_permissions","repository_list","repository_add","repository_remove","provider_discover","provider_details_remote","provider_install_remote","provider_upgrade_remote","provider_uninstall_remote","provider_health_check","provider_installed_list"];
    if !ALLOWED.contains(&command.as_str()) && command != "reviewed_shell" && command != "host_shell_session" && command != "host_shell_authorization" { return Err("Unsupported management command".into()); }
    ensure_management_allowed(&command)?;
    tauri::async_runtime::spawn_blocking(move || {
    let state = app.state::<Backend>();
    let mut bridge = state.0.lock().map_err(|_| "Manager lock unavailable")?;
    // A command queued on this lock may have passed the first check before the
    // installer reserved the same lock. Admission is rechecked at dispatch.
    ensure_management_allowed(&command)?;
    bridge.call(&command,args)
    }).await.map_err(|e| e.to_string())?
}

#[tauri::command]
fn autostart(enabled: bool, app: tauri::AppHandle, state: State<'_, Backend>) -> Result<(),String> {
    use winreg::{RegKey, enums::HKEY_CURRENT_USER};
    let mut bridge = state.0.lock().map_err(|_| "Manager lock unavailable")?;
    // This command also mutates the Windows Run entry, before the Manager RPC.
    ensure_management_allowed("configure")?;
    let key = RegKey::predef(HKEY_CURRENT_USER).create_subkey("Software\\Microsoft\\Windows\\CurrentVersion\\Run").map_err(|e| e.to_string())?.0;
    let executable = std::env::current_exe().map_err(|e| e.to_string())?;
    let legacy_registration = format!("\"{}\"", executable.display());
    let own_registration = format!("{legacy_registration} --autostart");
    let previous: Option<String> = match key.get_value("PLADesktop") { Ok(value)=>Some(value), Err(error) if error.kind()==std::io::ErrorKind::NotFound=>None, Err(error)=>return Err(error.to_string()) };
    if previous.as_ref().is_some_and(|value| !value.eq_ignore_ascii_case(&own_registration) && !value.eq_ignore_ascii_case(&legacy_registration)) {
        return Err("A different PLA Desktop startup registration exists; it was preserved".into());
    }
    if enabled {
        key.set_value("PLADesktop", &own_registration).map_err(|e|e.to_string())?;
    } else { match key.delete_value("PLADesktop") { Ok(_) => (), Err(e) if e.kind() == std::io::ErrorKind::NotFound => (), Err(e) => return Err(e.to_string()) } }
    let _ = app;
    if let Err(error)=bridge.call("configure", json!({"autostart":enabled})) {
        let restored=if let Some(value)=previous {key.set_value("PLADesktop",&value)} else {match key.delete_value("PLADesktop") {Ok(())=>Ok(()),Err(e) if e.kind()==std::io::ErrorKind::NotFound=>Ok(()),Err(e)=>Err(e)}};
        return Err(if restored.is_ok(){error}else{format!("{error}; could not restore Windows startup registration")});
    }
    Ok(())
}

#[tauri::command]
fn autostart_status() -> Result<bool,String> {
    use winreg::{RegKey, enums::HKEY_CURRENT_USER};
    let key = match RegKey::predef(HKEY_CURRENT_USER)
        .open_subkey("Software\\Microsoft\\Windows\\CurrentVersion\\Run") {
        Ok(key) => key,
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => return Ok(false),
        Err(error) => return Err(error.to_string()),
    };
    let executable = std::env::current_exe().map_err(|e| e.to_string())?;
    let expected = format!("\"{}\" --autostart", executable.display());
    match key.get_value::<String,_>("PLADesktop") {
        Ok(value) => Ok(value.eq_ignore_ascii_case(&expected)),
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => Ok(false),
        Err(error) => Err(error.to_string()),
    }
}

#[tauri::command]
fn official_link(topic: String) -> Result<(), String> {
    let url = match topic.as_str() {
        "tunnels" => "https://platform.openai.com/settings/organization/tunnels",
        "keys" => "https://platform.openai.com/api-keys",
        "guide" => "https://developers.openai.com/api/docs/guides/secure-mcp-tunnels",
        "releases" => "https://github.com/ymao31196-blip/plus-local-agent/releases",
        _ => return Err("Unknown help topic".into())
    };
    // Fixed official URLs; no user-controlled arguments or general Shell interface.
    let system_root = std::env::var_os("SystemRoot").ok_or("Windows system directory is unavailable")?;
    Command::new(std::path::PathBuf::from(system_root).join("System32/rundll32.exe")).args(["url.dll,FileProtocolHandler",url]).creation_flags(0x08000000).spawn().map_err(|e|e.to_string())?;
    Ok(())
}

fn restore_autostart_after_upgrade(app: &tauri::AppHandle) -> Result<(), String> {
    use winreg::{RegKey, enums::HKEY_CURRENT_USER};
    let backend = app.state::<Backend>();
    let preference = backend.0.lock().map_err(|_| "Manager lock unavailable")?
        .call("autostart_preference", json!({}))?;
    let enabled = preference["enabled"] == true;
    if !enabled { return Ok(()); }
    let exe = std::env::current_exe().map_err(|e| e.to_string())?;
    let key = RegKey::predef(HKEY_CURRENT_USER)
        .create_subkey("Software\\Microsoft\\Windows\\CurrentVersion\\Run")
        .map_err(|e| e.to_string())?.0;
    let legacy = format!(r#""{}""#, exe.display());
    let desired = format!("{legacy} --autostart");
    let previous = key.get_value::<String, _>("PLADesktop");
    if matches!(&previous, Err(e) if e.kind() == std::io::ErrorKind::NotFound)
        || previous.as_ref().is_ok_and(|value| value.eq_ignore_ascii_case(&legacy)) {
        key.set_value("PLADesktop", &desired).map_err(|e| e.to_string())?;
    }
    Ok(())
}

fn show(app: &tauri::AppHandle) {
    if let Some(window) = app.get_webview_window("main") { let _=window.show(); let _=window.unminimize(); let _=window.set_focus(); }
}

enum TrayRequest { Overview, Stop, Quit }

fn request_main_window(app: &tauri::AppHandle, request: TrayRequest) {
    let Some(window) = app.get_webview_window("main") else { return; };
    // A tray menu is an intent, not approval. If the main window cannot show
    // the confirmation, do not stop or exit through a native fallback.
    if window.show().is_err() || window.unminimize().is_err() || window.set_focus().is_err() {
        return;
    }
    let action = match request {
        TrayRequest::Overview => "overview",
        TrayRequest::Stop => "stop",
        TrayRequest::Quit => "quit",
    };
    let _ = app.emit_to("main", "desktop-tray-request", action);
}

fn main() {
    tauri::Builder::default()
        .plugin(tauri_plugin_single_instance::init(|app, _, _| show(app)))
        .invoke_handler(tauri::generate_handler![manage, autostart, autostart_status, official_link, quit_app,
            desktop_start, desktop_start_progress, desktop_stop,
            signed_updates::signed_update_check, signed_updates::signed_update_install])
        .setup(|app| {
            let resources = app.path().resource_dir()?.join("resources");
            let arguments: Vec<String> = std::env::args().collect();
            let data = if let Some(position) = arguments.iter().position(|arg| arg == "--data-dir") {
                std::path::PathBuf::from(arguments.get(position+1).ok_or("--data-dir requires a path")?)
            } else { app.path().app_local_data_dir()? };
            std::fs::create_dir_all(&data)?;
            let signal = StopSignal::default();
            app.manage(Backend(Mutex::new(Bridge::new(resources, data, signal.clone(), signed_updates::is_installing)), signal));
            app.manage(signed_updates::PendingUpdate(Mutex::new(None)));
            app.manage(launch::Lifecycle::default());
            signed_updates::register_updater(app.handle())?;
            // NSIS may remove the Run entry while uninstalling the old package.
            // Restore it only when the saved user preference is enabled.
            let _ = restore_autostart_after_upgrade(app.handle());
            let open=MenuItem::with_id(app,"open","打开管理界面 / Open",true,None::<&str>)?;
            let start=MenuItem::with_id(app,"start","启动 PLA",true,None::<&str>)?;
            let stop=MenuItem::with_id(app,"stop","停止 PLA 服务",true,None::<&str>)?;
            let status=MenuItem::with_id(app,"status","查看状态 / Status",true,None::<&str>)?;
            let quit=MenuItem::with_id(app,"quit","彻底退出 / Quit",true,None::<&str>)?;
            let menu=Menu::with_items(app,&[&open,&status,&start,&stop,&quit])?;
            let mut tray=TrayIconBuilder::new().menu(&menu).tooltip("PLA Desktop — ChatGPT is the interface")
                .on_menu_event(|app,event| match event.id.as_ref() {
                    "open" => show(app),
                    "status" => request_main_window(app, TrayRequest::Overview),
                    "start" => {
                        if signed_updates::is_installing() { show(app); return; }
                        let Some(permit) = app.state::<launch::Lifecycle>().begin() else { return; };
                        let app = app.clone();
                        tauri::async_runtime::spawn_blocking(move || {
                            let result = launch_desktop(&app, permit, StartSource::Desktop);
                            if result.is_err() || result.as_ref().is_ok_and(|value|
                                matches!(value["outcome"].as_str(), Some("needs_config" | "local_waiting" | "remote_failed" | "launch_unconfirmed"))) {
                                show(&app);
                            }
                        });
                    },
                    "stop" => request_main_window(app, TrayRequest::Stop),
                    "quit" => request_main_window(app, TrayRequest::Quit),
                    _ => ()
                }).on_tray_icon_event(|tray,event| if let TrayIconEvent::Click{button:MouseButton::Left,button_state:MouseButtonState::Up,..}=event {show(tray.app_handle());});
            if let Some(icon)=app.default_window_icon() {tray=tray.icon(icon.clone());}
            tray.build(app)?;
            if arguments.iter().any(|arg| arg == "--autostart") {
                // Login launch is headless and honors the preference in the shared path.
                if let Some(window) = app.get_webview_window("main") { let _ = window.hide(); }
                if let Some(permit) = app.state::<launch::Lifecycle>().begin() {
                    let handle = app.handle().clone();
                    tauri::async_runtime::spawn_blocking(move || {
                        let _ = launch_desktop(&handle, permit, StartSource::Login);
                    });
                }
            } else {
                show(&app.handle());
            }
            Ok(())
        })
        .on_window_event(|window,event| if let tauri::WindowEvent::CloseRequested{api,..}=event {api.prevent_close();let _=window.hide();})
        .build(tauri::generate_context!()).expect("Failed to initialize PLA Desktop")
        .run(|app,event| if let tauri::RunEvent::Exit=event { app.state::<launch::Lifecycle>().close(); let state=app.state::<Backend>(); if let Ok(mut bridge)=state.0.try_lock() { let _=bridge.stop(true); }; });
}

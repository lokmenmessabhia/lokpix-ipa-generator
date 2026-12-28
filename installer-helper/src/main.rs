//! Signs an .ipa with an Apple ID and installs it on a connected iPhone.
//!
//! LokPix IPA Generator starts this program and talks to it over stdin and
//! stdout, one JSON object per line. The Apple ID password arrives on stdin
//! only: never as an argument, never in a file, and it is never printed.
//!
//! `lokpix-install watch` reports the connected iPhones at every change, until
//! stdin closes:
//!     {"event": "devices", "items": [...], "problem": "..." or null}
//! `lokpix-install developer-mode` reads one request line: {"udid": "..."}
//! then writes {"event": "restarting"} if the iPhone restarts, and ends with
//!     {"event": "done", "result": "on", "confirm" or "settings"} or an error
//! `lokpix-install install` reads one request line:
//!     {"apple_id": "...", "password": "...", "ipa": "...", "udid": "..."}
//! then writes events:
//!     {"event": "status", "text": "..."}
//!     {"event": "progress", "value": 0.0 to 1.0}
//!     {"event": "code", "sms": bool, "numbers": [...], "error": "..." or null}
//!         answer: {"code": "123456"}, {"sms": number id}, {"devices": true},
//!                 {"resend": true}; anything else cancels
//!     {"event": "certificates", "items": [...]}
//!         answer: {"revoke": ["serial", ...]}; an empty list cancels
//!     {"event": "done"} or {"event": "error", "kind": "...", "message": "..."}

use std::collections::HashMap;
use std::io::{BufRead, Write};
use std::path::PathBuf;
use std::process::ExitCode;
use std::time::{Duration, Instant};

use idevice::IdeviceService;
use idevice::amfi::AmfiClient;
use idevice::diagnostics_relay::DiagnosticsRelayClient;
use idevice::lockdown::LockdownClient;
use idevice::provider::{IdeviceProvider, UsbmuxdProvider};
use idevice::usbmuxd::{Connection, UsbmuxdAddr, UsbmuxdConnection, UsbmuxdDevice};
use isideload::SideloadError;
use isideload::anisette::remote_v3::RemoteV3AnisetteProvider;
use isideload::auth::apple_account::{
    AppleAccount, TwoFactorCallbackParams, TwoFactorCallbackResponse,
};
use isideload::dev::certificates::DevelopmentCertificate;
use isideload::dev::developer_session::DeveloperSession;
use isideload::dev::devices::DevicesApi;
use isideload::sideload::SideloaderBuilder;
use isideload::sideload::builder::MaxCertsBehavior;
use isideload::sideload::install::install_app;
use isideload::util::callbacks::ExtensionsBehaviorCallbackBox;
use isideload::util::device::IdeviceInfo;
use isideload::util::keyring_storage::KeyringStorage;
use rootcause::prelude::*;
use serde_json::{Value, json};

/// Name in Windows Credential Manager for the signing key and device identity.
const STORAGE_NAME: &str = "LokPix IPA Generator";
/// Shown next to the certificate in the user's Apple account.
const MACHINE_NAME: &str = "LokPix IPA Generator";

fn send(value: Value) {
    let mut out = std::io::stdout().lock();
    let _ = writeln!(out, "{value}");
    let _ = out.flush();
}

fn status(text: &str) {
    send(json!({"event": "status", "text": text}));
}

fn progress(value: f64) {
    send(json!({"event": "progress", "value": value.clamp(0.0, 1.0)}));
}

/// Next line from the window, or None when it has gone away.
fn receive() -> Option<Value> {
    let mut line = String::new();
    match std::io::stdin().lock().read_line(&mut line) {
        Ok(n) if n > 0 => serde_json::from_str(line.trim_start_matches('\u{feff}')).ok(),
        _ => None,
    }
}

fn two_factor_answer(answer: Option<Value>) -> TwoFactorCallbackResponse {
    let Some(answer) = answer else {
        return TwoFactorCallbackResponse::Abort;
    };
    if let Some(code) = answer["code"].as_str() {
        TwoFactorCallbackResponse::SubmitCode(code.trim().to_string())
    } else if let Some(id) = answer["sms"].as_u64().and_then(|id| u32::try_from(id).ok()) {
        TwoFactorCallbackResponse::SendSms(id)
    } else if answer["devices"] == true {
        TwoFactorCallbackResponse::SendToDevices
    } else if answer["resend"] == true {
        TwoFactorCallbackResponse::ResendCode
    } else {
        TwoFactorCallbackResponse::Abort
    }
}

async fn ask_code(params: TwoFactorCallbackParams) -> Result<TwoFactorCallbackResponse, Report> {
    let numbers: Vec<_> = params
        .numbers
        .iter()
        .map(|n| json!({"id": n.id, "number": n.number_with_dial_code}))
        .collect();
    send(json!({
        "event": "code",
        "sms": params.sms,
        "unknown": params.unknown,
        "numbers": numbers,
        "error": params.last_error,
    }));
    Ok(two_factor_answer(receive()))
}

/// Apple limits the number of certificates. Never revoke one without asking:
/// apps that were signed with it stop working.
async fn ask_certificates(
    certificates: Vec<DevelopmentCertificate>,
) -> Result<Option<Vec<String>>, Report> {
    let items: Vec<_> = certificates
        .iter()
        .filter_map(|c| {
            let serial = c.serial_number.as_ref()?;
            Some(json!({"serial": serial, "name": c.name, "machine": c.machine_name}))
        })
        .collect();
    send(json!({"event": "certificates", "items": items}));
    let chosen: Vec<String> = receive()
        .and_then(|a| a["revoke"].as_array().cloned())
        .unwrap_or_default()
        .iter()
        .filter_map(|v| v.as_str().map(str::to_string))
        .collect();
    Ok((!chosen.is_empty()).then_some(chosen))
}

async fn usb_devices() -> Result<Vec<UsbmuxdDevice>, Report> {
    let mut mux = UsbmuxdConnection::default()
        .await
        .context("Apple device service is not available")?;
    let mut devices = mux.get_devices().await?;
    devices.retain(|d| matches!(d.connection_type, Connection::Usb));
    Ok(devices)
}

fn provider(device: &UsbmuxdDevice) -> Result<UsbmuxdProvider, Report> {
    Ok(device.to_provider(UsbmuxdAddr::from_env_var()?, "lokpix-install"))
}

async fn lockdown_session(provider: &UsbmuxdProvider) -> Result<LockdownClient, Report> {
    let mut lockdown = LockdownClient::connect(provider).await?;
    let pairing = provider
        .get_pairing_file()
        .await
        .context("Could not read the device pairing file")?;
    lockdown
        .start_session(&pairing)
        .await
        .context("Could not start a lockdown session")?;
    Ok(lockdown)
}

/// None on iOS 15 and older, which have no Developer Mode.
async fn developer_mode(lockdown: &mut LockdownClient) -> Option<bool> {
    lockdown
        .get_value(Some("DeveloperModeStatus"), Some("com.apple.security.mac.amfi"))
        .await
        .ok()?
        .as_boolean()
}

/// Turns Developer Mode on as far as Apple lets a computer do it. With a passcode
/// the computer can only make the switch visible in Settings; the owner turns it on.
async fn turn_on_developer_mode() -> Result<(), Report> {
    let request = receive().ok_or_else(|| report!("No request received"))?;
    let udid = request["udid"].as_str().unwrap_or_default().to_string();
    let find = async || -> Result<UsbmuxdDevice, Report> {
        let device = usb_devices().await?.into_iter().find(|d| d.udid == udid);
        Ok(device.ok_or_else(|| report!("The iPhone is no longer connected"))?)
    };
    let done = |result: &str| send(json!({"event": "done", "result": result}));

    let provider_now = provider(&find().await?)?;
    let mut lockdown = lockdown_session(&provider_now).await?;
    match developer_mode(&mut lockdown).await {
        Some(true) => {
            done("on");
            return Ok(());
        }
        Some(false) => {}
        None => return Err(report!("This iPhone has no Developer Mode. It needs iOS 16 or newer")),
    }
    let passcode = lockdown.get_value(Some("PasswordProtected"), None).await;
    let passcode = passcode.ok().and_then(|v| v.as_boolean()).unwrap_or(true);
    let started = !passcode
        && AmfiClient::connect(&provider_now).await?.enable_developer_mode().await.is_ok();
    if !started {
        // A new connection: the service may close the old one after a refusal.
        AmfiClient::connect(&provider_now).await?.reveal_developer_mode_option_in_ui().await?;
        done("settings");
        return Ok(());
    }

    send(json!({"event": "restarting"}));
    let start = Instant::now();
    let mut restarted = false;
    while start.elapsed() < Duration::from_secs(300) {
        tokio::time::sleep(Duration::from_secs(2)).await;
        let Ok(device) = find().await else {
            restarted = true;
            continue;
        };
        if !restarted {
            continue;
        }
        // Until the iPhone has started and is unlocked, these fail: try again.
        let confirm = async {
            let provider = provider(&device)?;
            let mut lockdown = lockdown_session(&provider).await?;
            if developer_mode(&mut lockdown).await == Some(true) {
                return Ok::<_, Report>("on");
            }
            AmfiClient::connect(&provider).await?.accept_developer_mode().await?;
            Ok("confirm")
        };
        if let Ok(Ok(result)) = tokio::time::timeout(Duration::from_secs(10), confirm).await {
            done(result);
            return Ok(());
        }
    }
    done("confirm");
    Ok(())
}

/// Everything the side panel shows about one iPhone. It only reads.
async fn details(device: &UsbmuxdDevice) -> Result<Value, Report> {
    let provider = provider(device)?;
    let mut lockdown = lockdown_session(&provider).await?;
    let developer_mode = developer_mode(&mut lockdown).await;
    let mut domain = async |name: Option<&str>| {
        let value = lockdown.get_value(None, name).await.ok();
        value.and_then(plist::Value::into_dictionary).unwrap_or_default()
    };
    let main = domain(None).await;
    let battery = domain(Some("com.apple.mobile.battery")).await;
    let disk = domain(Some("com.apple.disk_usage")).await;
    let registry = match DiagnosticsRelayClient::connect(&provider).await {
        Ok(mut relay) => relay.ioregistry(None, None, Some("IOPMPowerSource")).await.ok(),
        Err(_) => None,
    };
    let registry = registry.flatten().unwrap_or_default();

    let text = |key: &str| main.get(key).and_then(plist::Value::as_string);
    let number = |from: &plist::Dictionary, key: &str| {
        from.get(key).and_then(plist::Value::as_signed_integer)
    };
    let name = text("DeviceName").ok_or_else(|| report!("The iPhone did not give its name"))?;
    let health = match (number(&registry, "NominalChargeCapacity"), number(&registry, "DesignCapacity")) {
        (Some(now), Some(new)) if now > 0 && new > 0 => Some((now * 100 / new).min(100)),
        _ => None,
    };
    let model = [text("ModelNumber"), text("RegionInfo")];
    Ok(json!({
        "udid": device.udid,
        "ready": true,
        "name": name,
        "ios": text("ProductVersion"),
        "build": text("BuildVersion"),
        "type": text("ProductType"),
        "model": model.into_iter().flatten().collect::<String>(),
        "developer_mode": developer_mode,
        "activation": text("ActivationState"),
        "serial": text("SerialNumber"),
        "imei": text("InternationalMobileEquipmentIdentity"),
        "disk_total": number(&disk, "TotalDiskCapacity"),
        "disk_free": number(&disk, "AmountDataAvailable"),
        "battery": number(&battery, "BatteryCurrentCapacity"),
        "charging": battery.get("BatteryIsCharging").and_then(plist::Value::as_boolean),
        "health": health,
        "cycles": number(&registry, "CycleCount"),
        "temperature": number(&registry, "Temperature").map(|t| t as f64 / 100.0),
    }))
}

/// Reports the connected iPhones now and at every change, until stdin closes.
async fn watch() -> Result<(), Report> {
    // The window holds the other end; it closes even if the window crashes.
    std::thread::spawn(|| {
        while receive().is_some() {}
        std::process::exit(0);
    });
    let mut known: HashMap<String, (Instant, Value)> = HashMap::new();
    let mut last = Value::Null;
    loop {
        let (devices, problem) = match usb_devices().await {
            Ok(devices) => (devices, None),
            Err(error) => (Vec::new(), Some(explain(&error).0)),
        };
        known.retain(|udid, _| devices.iter().any(|d| &d.udid == udid));
        let mut items = Vec::new();
        for device in &devices {
            let fresh = known
                .get(&device.udid)
                .filter(|(read, _)| read.elapsed() < Duration::from_secs(15));
            let item = match fresh {
                Some((_, item)) => item.clone(),
                None => match tokio::time::timeout(Duration::from_secs(8), details(device)).await {
                    Ok(Ok(item)) => {
                        known.insert(device.udid.clone(), (Instant::now(), item.clone()));
                        item
                    }
                    // It is locked or does not trust this computer yet: ask again next time.
                    _ => match known.get(&device.udid) {
                        Some((_, item)) => item.clone(),
                        None => json!({"udid": device.udid, "ready": false}),
                    },
                },
            };
            items.push(item);
        }
        let event = json!({"event": "devices", "items": items, "problem": problem});
        if event != last {
            send(event.clone());
            last = event;
        }
        tokio::time::sleep(Duration::from_millis(1500)).await;
    }
}

async fn install() -> Result<(), Report> {
    let request = receive().ok_or_else(|| report!("No request received"))?;
    let text = |key: &str| -> Result<String, Report> {
        match request[key].as_str() {
            Some(value) if !value.is_empty() => Ok(value.to_string()),
            _ => Err(report!("The request has no {key}")),
        }
    };
    let (apple_id, password) = (text("apple_id")?, text("password")?);
    let (ipa, udid) = (PathBuf::from(text("ipa")?), text("udid")?);
    // The library unpacks a file to a temporary folder, but would change a folder in place.
    if !ipa.is_file() {
        bail!("The .ipa file was not found");
    }

    status("Checking the iPhone…");
    let devices = usb_devices().await?;
    let device = devices
        .iter()
        .find(|d| d.udid == udid)
        .ok_or_else(|| report!("The iPhone is no longer connected"))?;
    let device = provider(device)?;
    let info = IdeviceInfo::from_device(&device).await?;

    status("Signing in to Apple…");
    let storage = || Box::new(KeyringStorage::new(STORAGE_NAME.to_string()));
    let anisette = RemoteV3AnisetteProvider::default_provider()?.set_storage(storage());
    let mut account = AppleAccount::builder(&apple_id)
        .anisette_provider(anisette)
        .login(&password, ask_code)
        .await?;
    drop(password);
    let session = DeveloperSession::from_account(&mut account).await?;

    status("Preparing the certificate and profile…");
    let mut sideloader =
        SideloaderBuilder::<_, ExtensionsBehaviorCallbackBox>::new(session, apple_id)
            .max_certs_behavior(MaxCertsBehavior::Prompt(ask_certificates))
            .storage(storage())
            .machine_name(MACHINE_NAME.to_string())
            .build();
    let team = sideloader.get_team().await?;
    sideloader
        .get_dev_session()
        .ensure_device_registered(&team, &info.name, &info.udid, None)
        .await?;

    let (signed, _) = sideloader
        .sign_app(
            ipa,
            Some(team),
            Some(async |value: f32| {
                if value >= 0.3 {
                    status("Signing the app…");
                }
                progress(f64::from(value) * 0.4);
            }),
            None,
            Some(&info.udid),
        )
        .await?;

    status("Installing on the iPhone…");
    let result = install_app(&device, &signed, |percent| {
        progress(0.4 + percent as f64 / 100.0 * 0.6);
    })
    .await;
    let _ = std::fs::remove_dir_all(&signed);
    result?;
    send(json!({"event": "done"}));
    Ok(())
}

/// A short code the window turns into advice, and the plain reason.
fn explain(error: &Report) -> (&'static str, String) {
    // The reasons only, without the source file positions a full report has.
    let mut reasons: Vec<String> = Vec::new();
    for cause in error.iter_reports() {
        let text = cause.format_current_context().to_string().trim().to_string();
        if !text.is_empty() && !reasons.contains(&text) {
            reasons.push(text);
        }
    }
    let full = reasons.join(". ");
    for cause in error.iter_reports() {
        if let Some(known) = cause.downcast_current_context::<SideloadError>() {
            let kind = match known {
                SideloadError::AuthWithMessage(-20209, _) => "locked",
                SideloadError::AuthWithMessage(..) => "login",
                SideloadError::DeveloperError(7460, _) => "certificates",
                SideloadError::DeveloperError(..) => "developer",
                SideloadError::InvalidBundle(_) => "bundle",
                SideloadError::IdeviceError(e)
                    if e.to_string().contains("maximum number of installed apps") =>
                {
                    "max_apps"
                }
                SideloadError::IdeviceError(_) => "device",
                _ => "other",
            };
            return (kind, known.to_string());
        }
        let text = cause.format_current_context().to_string();
        for (needle, kind) in [
            ("No 2FA code provided", "cancelled"),
            ("Not enough available app IDs", "app_ids"),
            ("anisette", "helper_server"),
            ("provisioning socket", "helper_server"),
            ("Apple device service", "no_service"),
            ("device lockdown", "device"),
            ("device pairing file", "trust"),
            ("lockdown session", "trust"),
        ] {
            if text.contains(needle) {
                return (kind, full);
            }
        }
    }
    ("other", full)
}

#[tokio::main]
async fn main() -> ExitCode {
    #[allow(deprecated)]
    let _ = rustls::crypto::ring::default_provider().install_default();
    let _ = isideload::init();
    let result = match std::env::args().nth(1).as_deref() {
        Some("watch") => watch().await,
        Some("developer-mode") => turn_on_developer_mode().await,
        Some("install") => install().await,
        _ => {
            eprintln!("lokpix-install is started by LokPix IPA Generator.");
            return ExitCode::from(2);
        }
    };
    if let Err(error) = result {
        let (kind, message) = explain(&error);
        send(json!({"event": "error", "kind": kind, "message": message}));
        return ExitCode::FAILURE;
    }
    ExitCode::SUCCESS
}

#[cfg(test)]
mod tests {
    use super::*;
    use isideload::sideload::application::Application;

    #[test]
    fn answers() {
        use TwoFactorCallbackResponse::*;
        let parse = |v: Value| two_factor_answer(Some(v));
        assert!(matches!(parse(json!({"code": " 123456 "})), SubmitCode(c) if c == "123456"));
        assert!(matches!(parse(json!({"sms": 2})), SendSms(2)));
        assert!(matches!(parse(json!({"devices": true})), SendToDevices));
        assert!(matches!(parse(json!({"resend": true})), ResendCode));
        assert!(matches!(parse(json!({"cancel": true})), Abort));
        assert!(matches!(two_factor_answer(None), Abort));
    }

    #[test]
    fn errors_get_a_kind() {
        let login: Report = SideloadError::AuthWithMessage(-22406, "Wrong password".into()).into();
        let error = login.context("Failed to log in").into();
        assert_eq!(explain(&error).0, "login");
        assert!(explain(&error).1.contains("Wrong password"));
        let other: Report = report!("Low level").context("Something else").into();
        assert_eq!(explain(&other), ("other", "Something else. Low level".to_string()));
    }

    /// Set LOKPIX_TEST_IPA to check that an .ipa made by the app can be read.
    #[test]
    fn reads_our_ipa() {
        let Ok(path) = std::env::var("LOKPIX_TEST_IPA") else {
            return;
        };
        let app = Application::new(path.into()).unwrap();
        assert_eq!(app.main_bundle_id().unwrap(), "com.example.demonotes");
    }
}

//! Signs an .ipa with an Apple ID and installs it on a connected iPhone.
//!
//! LokPix IPA Generator starts this program and talks to it over stdin and
//! stdout, one JSON object per line. The Apple ID password arrives on stdin
//! only: never as an argument, never in a file, and it is never printed.
//!
//! `lokpix-install devices` prints the connected devices and exits.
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

use std::io::{BufRead, Write};
use std::path::PathBuf;
use std::process::ExitCode;

use idevice::provider::UsbmuxdProvider;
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

async fn list_devices() -> Result<(), Report> {
    let mut items = Vec::new();
    for device in usb_devices().await? {
        // Fails while the iPhone is locked or does not trust this computer.
        let info = IdeviceInfo::from_device(&provider(&device)?).await.ok();
        items.push(json!({
            "udid": device.udid,
            "name": info.as_ref().map(|i| &i.name),
            "ios": info.as_ref().map(|i| &i.version),
            "ready": info.is_some(),
        }));
    }
    send(json!({"event": "devices", "items": items}));
    Ok(())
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
        Some("devices") => list_devices().await,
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

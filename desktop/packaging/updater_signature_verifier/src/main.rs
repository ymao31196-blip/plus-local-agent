//! Public verification only. Matches tauri-plugin-updater 2.11.0 verification:
//! Standard Base64 outer encoding, Minisign decode, verify(..., true).
use base64::{engine::general_purpose::STANDARD, Engine};
use minisign_verify::{PublicKey, Signature};
use std::{env, fs, process::ExitCode};

fn decode(path: &str) -> Result<String, String> {
    let s = fs::read_to_string(path).map_err(|_| "cannot read public evidence")?;
    let bytes = STANDARD.decode(s.trim()).map_err(|_| "invalid outer base64")?;
    String::from_utf8(bytes).map_err(|_| "invalid outer UTF-8".into())
}
fn run() -> Result<(), String> {
    let a: Vec<String> = env::args().collect();
    if a.len() != 6 {
        return Err("usage: pla-updater-signature-verifier PUBLIC_KEY SIGNATURE INSTALLER EXPECTED_VERSION EXPECTED_SIGNED_FILENAME".into());
    }
    let key = PublicKey::decode(&decode(&a[1])?).map_err(|_| "invalid public key")?;
    let sig_text = decode(&a[2])?;
    let sig = Signature::decode(&sig_text).map_err(|_| "invalid signature")?;
    let mut data = fs::read(&a[3]).map_err(|_| "cannot read installer")?;
    if data.is_empty() { return Err("empty installer".into()); }
    key.verify(&data, &sig, true).map_err(|_| "signature rejects installer")?;
    let fields: Vec<&str> = sig.trusted_comment().split('\t').collect();
    let version: Vec<&str> = fields.iter().filter_map(|s| s.strip_prefix("version:")).collect();
    let file: Vec<&str> = fields.iter().filter_map(|s| s.strip_prefix("file:")).collect();
    if version != vec![a[4].as_str()] || file != vec![a[5].as_str()] {
        return Err("authenticated version or filename mismatch".into());
    }
    // Never mutate files. One-bit matrix and tampered trusted metadata test
    // exercise both the content and global comment signature.
    let at = data.len() / 2;
    data[at] ^= 1;
    if key.verify(&data, &sig, true).is_ok() {
        return Err("modified installer unexpectedly accepted".into());
    }
    data[at] ^= 1;
    let changed_text = sig_text.replace(
        &format!("version:{}", a[4]), "version:TAMPERED-VERSION");
    if changed_text == sig_text { return Err("negative metadata fixture unchanged".into()); }
    let changed = Signature::decode(&changed_text).map_err(|_| "invalid negative metadata fixture")?;
    if key.verify(&data, &changed, true).is_ok() {
        return Err("modified trusted metadata unexpectedly accepted".into());
    }
    key.verify(&data, &sig, true).map_err(|_| "restored memory copy rejected")?;
    println!("signature_valid=true\ncontent_tamper_rejected=true\ntrusted_comment_tamper_rejected=true\nauthenticated_version_match=true\nauthenticated_file_match=true");
    Ok(())
}
fn main() -> ExitCode {
    match run() {
        Ok(()) => ExitCode::SUCCESS,
        Err(e) => { eprintln!("{e}"); ExitCode::FAILURE }
    }
}

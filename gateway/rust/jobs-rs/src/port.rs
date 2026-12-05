//! The Rust port of `services/jobs.py`.
//!
//! Replace each `unimplemented!` with the port of the source function. Return `Err` where
//! the source throws or raises: the caller gets an error there too. After changing a
//! signature, run `rust-anything refresh` to regenerate the bindings. `rust-anything diff` checks
//! behavior against what the source recorded.

#![forbid(unsafe_code)]

/// Port of `sse_message` (`services/jobs.py:55`).
pub fn sse_message(event: String, data: String) -> Result<String, String> {
    let _ = (&event, &data);
    unimplemented!("port `sse_message` from services/jobs.py")
}

/// Port of `build_turbo_payload` (`services/jobs.py:134`).
pub fn build_turbo_payload(
    subject: String,
    script: String,
    settings: serde_json::Value,
) -> Result<serde_json::Value, String> {
    let _ = (&subject, &script, &settings);
    unimplemented!("port `build_turbo_payload` from services/jobs.py")
}

/// Port of `normalize_youtube_metadata` (`services/jobs.py:252`).
pub fn normalize_youtube_metadata(raw: serde_json::Value) -> Result<serde_json::Value, String> {
    let _ = &raw;
    unimplemented!("port `normalize_youtube_metadata` from services/jobs.py")
}

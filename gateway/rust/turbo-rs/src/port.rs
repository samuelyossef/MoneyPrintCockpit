//! The Rust port of `services/turbo.py`.

#![forbid(unsafe_code)]

use serde_json::Value;

/// Duplicate of `services/turbo.py::api_key` (kept in Python: reads the environment, so the
/// recording holds this machine's value). Reproduced here so `turbo_headers`, which calls it,
/// needs no FFI hop back into Python. Reads the same environment/file state at call time, so
/// it stays in step with the kept original by construction, not by copying a recorded value.
fn api_key() -> String {
    let key_file = std::env::var("MPT_API_KEY_FILE").unwrap_or_default();
    if !key_file.is_empty()
        && std::path::Path::new(&key_file).is_file()
        && let Ok(content) = std::fs::read_to_string(&key_file)
    {
        return content.trim().to_string();
    }
    std::env::var("MPT_API_KEY").unwrap_or_default()
}

/// Port of `turbo_headers` (`services/turbo.py:21`).
pub fn turbo_headers() -> Result<Value, String> {
    let key = api_key();
    Ok(if key.is_empty() {
        serde_json::json!({})
    } else {
        serde_json::json!({ "x-api-key": key })
    })
}

/// httpx exception class names for which `isinstance(exc, (ConnectError, ConnectTimeout))`
/// is true - no further subclasses exist in httpx today.
fn is_connect_exc(class_name: &str) -> bool {
    matches!(class_name, "ConnectError" | "ConnectTimeout")
}

/// httpx exception class names for which `isinstance(exc, httpx.TransportError)` is true,
/// i.e. `TransportError` itself and every class under it in httpx's hierarchy:
/// `NetworkError` (`ConnectError`, `ReadError`, `WriteError`, `CloseError`),
/// `TimeoutException` (`ConnectTimeout`, `PoolTimeout`, `ReadTimeout`, `WriteTimeout`),
/// `ProtocolError` (`LocalProtocolError`, `RemoteProtocolError`), `ProxyError`,
/// `UnsupportedProtocol`.
fn is_transport_exc(class_name: &str) -> bool {
    matches!(
        class_name,
        "TransportError"
            | "NetworkError"
            | "ConnectError"
            | "ReadError"
            | "WriteError"
            | "CloseError"
            | "TimeoutException"
            | "ConnectTimeout"
            | "PoolTimeout"
            | "ReadTimeout"
            | "WriteTimeout"
            | "ProtocolError"
            | "LocalProtocolError"
            | "RemoteProtocolError"
            | "ProxyError"
            | "UnsupportedProtocol"
    )
}

/// The class name an exception argument was recorded under (the `$object` marker
/// `pyconv::from_py` writes for any instance that keeps its state in `__dict__`).
fn exc_class_name(exc: &Value) -> &str {
    exc.get("$object").and_then(Value::as_str).unwrap_or("")
}

/// Port of `is_retryable` (`services/turbo.py:26`).
pub fn is_retryable(
    method: String,
    status: Option<i64>,
    exc: Option<Value>,
) -> Result<bool, String> {
    let idempotent = matches!(
        method.to_uppercase().as_str(),
        "GET" | "HEAD" | "PUT" | "DELETE"
    );
    if let Some(exc) = exc {
        let class_name = exc_class_name(&exc);
        return Ok(is_connect_exc(class_name) || (idempotent && is_transport_exc(class_name)));
    }
    Ok(status == Some(429)
        || (idempotent && status.is_some_and(|s| s == 408 || s == 425 || s >= 500)))
}

/// Port of `unwrap` (`services/turbo.py:76`).
pub fn unwrap(payload: Value) -> Result<Value, String> {
    if let Value::Object(ref map) = payload
        && let Some(data) = map.get("data")
    {
        return Ok(data.clone());
    }
    Ok(payload)
}

/// `str()` of a JSON value nested inside a container: strings get Python's quoted `repr`.
fn python_repr(v: &Value) -> String {
    match v {
        Value::String(s) => format!("'{}'", s.replace('\\', "\\\\").replace('\'', "\\'")),
        other => python_str(other),
    }
}

/// `str()` of a JSON value, matching Python's `str(x)` for the JSON-shaped values this
/// endpoint actually carries (turbo's `state`/`error` fields are always a string, a number,
/// a bool or absent; the list/dict cases are a defensive fallback, not a real response shape).
fn python_str(v: &Value) -> String {
    match v {
        Value::Null => "None".to_string(),
        Value::Bool(true) => "True".to_string(),
        Value::Bool(false) => "False".to_string(),
        Value::Number(n) => {
            if let Some(i) = n.as_i64() {
                i.to_string()
            } else if let Some(u) = n.as_u64() {
                u.to_string()
            } else {
                python_float_str(n.as_f64().unwrap_or(f64::NAN))
            }
        }
        Value::String(s) => s.clone(),
        Value::Array(items) => {
            format!(
                "[{}]",
                items.iter().map(python_repr).collect::<Vec<_>>().join(", ")
            )
        }
        Value::Object(map) => {
            let entries: Vec<String> = map
                .iter()
                .map(|(k, v)| {
                    format!(
                        "{}: {}",
                        python_repr(&Value::String(k.clone())),
                        python_repr(v)
                    )
                })
                .collect();
            format!("{{{}}}", entries.join(", "))
        }
    }
}

/// Python's `str(float)`: always has a `.` or an exponent, unlike Rust's default `Display`.
fn python_float_str(x: f64) -> String {
    if x.is_nan() {
        return "nan".to_string();
    }
    if x.is_infinite() {
        return if x > 0.0 { "inf" } else { "-inf" }.to_string();
    }
    let s = format!("{x}");
    if s.contains('.') || s.contains('e') || s.contains('E') {
        s
    } else {
        format!("{s}.0")
    }
}

/// Python truthiness of a JSON value (`bool(x)`), for the `payload.get(...) or ...` idiom.
fn truthy(v: &Value) -> bool {
    match v {
        Value::Null => false,
        Value::Bool(b) => *b,
        Value::Number(n) => {
            if let Some(i) = n.as_i64() {
                i != 0
            } else if let Some(u) = n.as_u64() {
                u != 0
            } else {
                // NaN != 0.0 is true in Rust too, so NaN (truthy in Python) falls out correctly.
                n.as_f64().unwrap_or(f64::NAN) != 0.0
            }
        }
        Value::String(s) => !s.is_empty(),
        Value::Array(a) => !a.is_empty(),
        Value::Object(o) => !o.is_empty(),
    }
}

/// `value or None`: `value` when truthy, `None` (here `Null`) otherwise.
fn or_none(v: Option<&Value>) -> Value {
    match v {
        Some(v) if truthy(v) => v.clone(),
        _ => Value::Null,
    }
}

/// Python's `float(x)` for a JSON value: numbers pass through, strings parse the way CPython's
/// own float parser does (optional sign/whitespace, `inf`/`nan`), bools are `0.0`/`1.0`; `None`
/// and containers are a `TypeError`, matching what `float()` itself raises for them.
fn py_float(v: &Value) -> Result<f64, String> {
    match v {
        Value::Number(n) => Ok(n.as_f64().unwrap_or(f64::NAN)),
        Value::Bool(b) => Ok(if *b { 1.0 } else { 0.0 }),
        Value::String(s) => {
            let t = s.trim();
            let normalized = t.strip_prefix('+').unwrap_or(t);
            match normalized.to_ascii_lowercase().as_str() {
                "inf" | "infinity" => return Ok(f64::INFINITY),
                "-inf" | "-infinity" => return Ok(f64::NEG_INFINITY),
                "nan" | "-nan" => return Ok(f64::NAN),
                _ => {}
            }
            t.parse::<f64>()
                .map_err(|_| format!("ValueError: could not convert string to float: '{s}'"))
        }
        Value::Null => Err(
            "TypeError: float() argument must be a string or a real number, not 'NoneType'"
                .to_string(),
        ),
        _ => Err(
            "TypeError: float() argument must be a string or a real number, not 'object'"
                .to_string(),
        ),
    }
}

/// Python's `int(x)` for a float already in hand: truncates toward zero; `NaN`/infinite raise,
/// matching CPython's `int(float)`.
fn py_int_from_f64(f: f64) -> Result<i64, String> {
    if f.is_nan() {
        return Err("ValueError: cannot convert float NaN to integer".to_string());
    }
    if f.is_infinite() {
        return Err("OverflowError: cannot convert float infinity to integer".to_string());
    }
    Ok(f.trunc() as i64)
}

/// Port of `map_turbo_state` (`services/turbo.py:80`).
///
/// `stage` (3rd element) keeps `failed_stage`'s own JSON type rather than forcing it to a
/// string: the original returns it unconverted (only `error`, in the failed branch, goes
/// through `str()`), so a non-string `failed_stage` must come back as the same type.
pub fn map_turbo_state(payload: Value) -> Result<(String, i64, Value, Option<String>), String> {
    let py_type_name = match &payload {
        Value::Object(_) => None,
        Value::Null => Some("NoneType"),
        Value::Bool(_) => Some("bool"),
        Value::String(_) => Some("str"),
        Value::Array(_) => Some("list"),
        Value::Number(n) if n.is_f64() => Some("float"),
        Value::Number(_) => Some("int"),
    };
    if let Some(name) = py_type_name {
        return Err(format!(
            "AttributeError: '{name}' object has no attribute 'get'"
        ));
    }
    let get = |key: &str| payload.get(key);

    let raw = python_str(get("state").unwrap_or(&Value::String(String::new()))).to_lowercase();
    let progress_input = or_none(get("progress"));
    let progress_input = if truthy(&progress_input) {
        progress_input
    } else {
        Value::from(0)
    };
    let progress = py_int_from_f64(py_float(&progress_input)?)?.clamp(0, 100);

    let error = or_none(get("error"));
    let stage = or_none(get("failed_stage"));

    if truthy(&error) || matches!(raw.as_str(), "-1" | "failed" | "failure" | "error") {
        let message = if truthy(&error) {
            python_str(&error)
        } else {
            "Falha no Turbo".to_string()
        };
        return Ok(("failed".to_string(), progress, stage, Some(message)));
    }
    let videos_truthy = get("videos").is_some_and(truthy);
    let combined_truthy = get("combined_videos").is_some_and(truthy);
    if matches!(
        raw.as_str(),
        "1" | "completed" | "complete" | "success" | "done" | "finished"
    ) || videos_truthy
        || combined_truthy
    {
        return Ok(("completed".to_string(), 100, Value::Null, None));
    }
    if matches!(raw.as_str(), "queued" | "pending" | "waiting") {
        return Ok(("queued".to_string(), progress, Value::Null, None));
    }
    // MoneyPrinterTurbo v1.3.7 uses state=4 for active processing.
    if matches!(raw.as_str(), "4" | "processing" | "running" | "rendering") {
        return Ok(("running".to_string(), progress, Value::Null, None));
    }
    Ok(("running".to_string(), progress, Value::Null, None))
}

/// Port of `turbo_relative_path` (`services/turbo.py:97`).
pub fn turbo_relative_path(uri: String) -> Result<String, String> {
    let marker = "/tasks/";
    Ok(match uri.find(marker) {
        Some(index) => uri[index + marker.len()..].to_string(),
        None => uri.trim_start_matches('/').to_string(),
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn retry_rules_match_turbo_py() {
        assert!(is_retryable("POST".to_string(), Some(429), None).unwrap());
        assert!(!is_retryable("POST".to_string(), Some(500), None).unwrap());
        assert!(is_retryable("GET".to_string(), Some(500), None).unwrap());
        assert!(is_retryable("get".to_string(), Some(408), None).unwrap());
        assert!(!is_retryable("POST".to_string(), None, None).unwrap());
        let connect_err = serde_json::json!({"$object": "ConnectError", "attrs": {}});
        assert!(is_retryable("POST".to_string(), None, Some(connect_err)).unwrap());
        let read_timeout = serde_json::json!({"$object": "ReadTimeout", "attrs": {}});
        assert!(is_retryable("PUT".to_string(), None, Some(read_timeout.clone())).unwrap());
        assert!(!is_retryable("POST".to_string(), None, Some(read_timeout)).unwrap());
    }

    #[test]
    fn unwrap_only_unpacks_a_data_key() {
        assert_eq!(
            unwrap(serde_json::json!({"data": 1})).unwrap(),
            serde_json::json!(1)
        );
        assert_eq!(
            unwrap(serde_json::json!({"x": 1})).unwrap(),
            serde_json::json!({"x": 1})
        );
        assert_eq!(
            unwrap(serde_json::json!([1, 2])).unwrap(),
            serde_json::json!([1, 2])
        );
    }

    #[test]
    fn map_turbo_state_branches() {
        assert_eq!(
            map_turbo_state(serde_json::json!({"state": "completed"})).unwrap(),
            ("completed".to_string(), 100, Value::Null, None)
        );
        assert_eq!(
            map_turbo_state(serde_json::json!({"state": "FAILED", "error": "boom"})).unwrap(),
            (
                "failed".to_string(),
                0,
                Value::Null,
                Some("boom".to_string())
            )
        );
        assert_eq!(
            map_turbo_state(serde_json::json!({"state": "4", "progress": 55.9})).unwrap(),
            ("running".to_string(), 55, Value::Null, None)
        );
        assert!(map_turbo_state(serde_json::json!(null)).is_err());
    }

    #[test]
    fn turbo_relative_path_strips_the_tasks_prefix() {
        assert_eq!(
            turbo_relative_path("https://x/tasks/a/b.mp4".to_string()).unwrap(),
            "a/b.mp4"
        );
        assert_eq!(turbo_relative_path("//a/b".to_string()).unwrap(), "a/b");
        assert_eq!(turbo_relative_path("a/b".to_string()).unwrap(), "a/b");
    }
}

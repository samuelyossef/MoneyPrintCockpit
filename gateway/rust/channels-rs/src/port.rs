//! The Rust port of `services/channels.py`.

#![forbid(unsafe_code)]

use regex::Regex;
use serde_json::Value;
use std::sync::LazyLock;

/// `main.py`'s `LANGUAGE_PATTERN`, anchored for `re.fullmatch`.
static LANGUAGE_PATTERN: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"^[a-z]{2,3}(-[A-Za-z0-9]{2,8})*$").expect("valid regex"));

/// `main.py`'s hex-color pattern, anchored for `re.fullmatch`.
static HEX_COLOR_PATTERN: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"^#[0-9A-F]{6}$").expect("valid regex"));

/// `main.py`'s `VOICE_BY_LANGUAGE`.
fn voice_by_language(prefix: &str) -> &'static str {
    match prefix {
        "pt" => "pt-BR-FranciscaNeural",
        "en" => "en-US-JennyNeural",
        "es" => "es-ES-ElviraNeural",
        "de" => "de-DE-KatjaNeural",
        _ => "pt-BR-FranciscaNeural",
    }
}

/// `container[key]` for a string `key`, matching Python's subscript errors for every container
/// type: `KeyError` for a `dict` missing the key, `TypeError` (with its container-specific
/// wording) for everything else that cannot be indexed by a string.
fn subscript_str_key<'a>(container: &'a Value, key: &str) -> Result<&'a Value, String> {
    match container {
        Value::Object(map) => map.get(key).ok_or_else(|| format!("KeyError: '{key}'")),
        Value::Array(_) => {
            Err("TypeError: list indices must be integers or slices, not str".to_string())
        }
        Value::String(_) => {
            Err("TypeError: string indices must be integers, not 'str'".to_string())
        }
        other => Err(format!(
            "TypeError: '{}' object is not subscriptable",
            py_type_name(other)
        )),
    }
}

/// `payload.get(...)` on a non-`dict` value: the `AttributeError` Python raises because the
/// value simply has no `get` attribute, for every exported function that calls `.get()` on its
/// top-level argument without first checking its type.
fn require_dict(v: &Value) -> Result<(), String> {
    if matches!(v, Value::Object(_)) {
        Ok(())
    } else {
        Err(format!(
            "AttributeError: '{}' object has no attribute 'get'",
            py_type_name(v)
        ))
    }
}

/// Python's type name for a JSON value, as it appears in a `TypeError`/`AttributeError` message.
fn py_type_name(v: &Value) -> &'static str {
    match v {
        Value::Null => "NoneType",
        Value::Bool(_) => "bool",
        Value::Number(n) if n.is_f64() => "float",
        Value::Number(_) => "int",
        Value::String(_) => "str",
        Value::Array(_) => "list",
        Value::Object(_) => "dict",
    }
}

/// `str()` of a JSON value nested inside a container: strings get Python's quoted `repr`.
fn python_repr(v: &Value) -> String {
    match v {
        Value::String(s) => format!("'{}'", s.replace('\\', "\\\\").replace('\'', "\\'")),
        other => python_str(other),
    }
}

/// `str(x)` for a JSON value, matching Python's `str()` (numbers, bools, `None`, and a
/// best-effort rendering of lists/dicts for the rare case a caller passes one where this
/// profile expects a scalar).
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
                let x = n.as_f64().unwrap_or(f64::NAN);
                let s = format!("{x}");
                if s.contains('.') || s.contains('e') {
                    s
                } else {
                    format!("{s}.0")
                }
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

/// `main.py`'s `VOICE_CHOICES`.
fn voice_choices(language: &str) -> &'static [&'static str] {
    match language {
        "pt-BR" => &["pt-BR-FranciscaNeural", "pt-BR-AntonioNeural"],
        "en-US" => &["en-US-JennyNeural", "en-US-GuyNeural"],
        "es-ES" => &["es-ES-ElviraNeural", "es-ES-AlvaroNeural"],
        "de-DE" => &["de-DE-KatjaNeural", "de-DE-ConradNeural"],
        _ => &[],
    }
}

/// Port of `clean_language` (`services/channels.py:26`).
pub fn clean_language(value: String) -> Result<String, String> {
    Ok(if LANGUAGE_PATTERN.is_match(&value) {
        value
    } else {
        "pt-BR".to_string()
    })
}

/// Port of `default_voice_for_language` (`services/channels.py:30`).
pub fn default_voice_for_language(language: String) -> Result<String, String> {
    let cleaned = clean_language(language)?;
    let prefix = cleaned.split_once('-').map_or(cleaned.as_str(), |(p, _)| p);
    Ok(voice_by_language(prefix).to_string())
}

/// Python's `dict.get(key, default)` as a borrowed `Value`.
fn get_or<'a>(obj: &'a Value, key: &str, default: &'a Value) -> &'a Value {
    obj.get(key).unwrap_or(default)
}

/// Port of `video_profile_from_settings` (`services/channels.py:35`).
pub fn video_profile_from_settings(format: String, settings: Value) -> Result<Value, String> {
    require_dict(&settings)?;
    let default_clip_duration = if format == "long" { 6 } else { 4 };
    let common: [(&str, Value); 14] = [
        (
            "voice_name",
            get_or(
                &settings,
                "voice_name",
                &Value::String("pt-BR-FranciscaNeural".to_string()),
            )
            .clone(),
        ),
        (
            "voice_rate",
            get_or(&settings, "voice_rate", &serde_json::json!(1.0)).clone(),
        ),
        (
            "voice_volume",
            get_or(&settings, "voice_volume", &serde_json::json!(1.0)).clone(),
        ),
        (
            "subtitle_enabled",
            get_or(&settings, "subtitle_enabled", &Value::Bool(true)).clone(),
        ),
        (
            "subtitle_position",
            get_or(
                &settings,
                "subtitle_position",
                &Value::String("bottom".to_string()),
            )
            .clone(),
        ),
        (
            "font_size",
            get_or(&settings, "font_size", &serde_json::json!(56)).clone(),
        ),
        (
            "text_fore_color",
            get_or(
                &settings,
                "text_fore_color",
                &Value::String("#FFFFFF".to_string()),
            )
            .clone(),
        ),
        (
            "stroke_color",
            get_or(
                &settings,
                "stroke_color",
                &Value::String("#000000".to_string()),
            )
            .clone(),
        ),
        (
            "stroke_width",
            get_or(&settings, "stroke_width", &serde_json::json!(1.5)).clone(),
        ),
        (
            "video_clip_duration",
            get_or(
                &settings,
                "video_clip_duration",
                &serde_json::json!(default_clip_duration),
            )
            .clone(),
        ),
        (
            "video_concat_mode",
            get_or(
                &settings,
                "video_concat_mode",
                &Value::String("script".to_string()),
            )
            .clone(),
        ),
        (
            "video_transition_mode",
            get_or(
                &settings,
                "video_transition_mode",
                &Value::String(String::new()),
            )
            .clone(),
        ),
        (
            "video_clip_speed",
            get_or(&settings, "video_clip_speed", &serde_json::json!(1.0)).clone(),
        ),
        (
            "bgm_type",
            get_or(&settings, "bgm_type", &Value::String(String::new())).clone(),
        ),
    ];
    // The leading keys come first, then `common`'s own keys in order - the same order Python's
    // `{"paragraph_number": ..., "video_count": ..., **common}` dict-literal spread produces.
    let mut profile = serde_json::Map::new();
    if format == "short" {
        profile.insert(
            "paragraph_number".to_string(),
            get_or(&settings, "paragraph_number", &serde_json::json!(5)).clone(),
        );
        profile.insert(
            "video_count".to_string(),
            get_or(&settings, "video_count", &serde_json::json!(1)).clone(),
        );
    } else {
        profile.insert(
            "target_minutes".to_string(),
            get_or(&settings, "target_minutes", &serde_json::json!(8)).clone(),
        );
    }
    for (key, value) in common {
        profile.insert(key.to_string(), value);
    }
    profile.insert(
        "bgm_volume".to_string(),
        get_or(&settings, "bgm_volume", &serde_json::json!(0.2)).clone(),
    );
    Ok(Value::Object(profile))
}

/// Python's `float(x)` for a JSON value, for the values this profile validates: numbers and
/// numeric strings convert; `None` and containers raise, same as the original's `(TypeError,
/// ValueError)` catch.
fn py_float(v: &Value) -> Option<f64> {
    match v {
        Value::Number(n) => n.as_f64(),
        Value::Bool(b) => Some(if *b { 1.0 } else { 0.0 }),
        Value::String(s) => {
            let t = s.trim();
            match t.to_ascii_lowercase().as_str() {
                "inf" | "infinity" | "+inf" | "+infinity" => Some(f64::INFINITY),
                "-inf" | "-infinity" => Some(f64::NEG_INFINITY),
                "nan" | "+nan" | "-nan" => Some(f64::NAN),
                _ => t.parse::<f64>().ok(),
            }
        }
        _ => None,
    }
}

/// Python's `int(x)` for a JSON value, matching `int()`'s own type rules: a float truncates
/// toward zero, but a string must be a pure integer literal (`int("56.0")` itself raises).
fn py_int(v: &Value) -> Option<i64> {
    match v {
        Value::Number(n) => n
            .as_i64()
            .or_else(|| n.as_u64().map(|u| u as i64))
            .or_else(|| n.as_f64().map(|f| f.trunc() as i64)),
        Value::Bool(b) => Some(if *b { 1 } else { 0 }),
        Value::String(s) => s.trim().parse::<i64>().ok(),
        _ => None,
    }
}

/// Python truthiness of a JSON value.
fn truthy(v: &Value) -> bool {
    match v {
        Value::Null => false,
        Value::Bool(b) => *b,
        Value::Number(n) => n.as_f64().unwrap_or(f64::NAN) != 0.0,
        Value::String(s) => !s.is_empty(),
        Value::Array(a) => !a.is_empty(),
        Value::Object(o) => !o.is_empty(),
    }
}

fn bad_request(detail: &str) -> String {
    format!("gateway.services.channels.HTTPException: 422: {detail}")
}

/// Port of `normalize_channel_profile` (`services/channels.py:152`).
///
/// `require_all` is accepted (the original's keyword-only parameter) but never read by the
/// original's own body either.
pub fn normalize_channel_profile(values: Value, require_all: bool) -> Result<Value, String> {
    let _ = require_all;
    require_dict(&values)?;
    let language_in = values
        .get("language")
        .map(python_str)
        .unwrap_or_else(|| "pt-BR".to_string());
    let language = clean_language(language_in)?;
    let voice_name_in = values.get("voice_name");
    let voice_name = match voice_name_in {
        Some(v) if truthy(v) => python_str(v),
        _ => default_voice_for_language(language.clone())?,
    };
    let allowed = voice_choices(&language);
    if allowed.is_empty() || !allowed.contains(&voice_name.as_str()) {
        return Err(bad_request(
            "A voz escolhida não é compatível com o idioma da narração.",
        ));
    }
    let mut profile = serde_json::Map::new();
    profile.insert("language".to_string(), Value::String(language));
    profile.insert("voice_name".to_string(), Value::String(voice_name));

    for (field, default, minimum, maximum) in [
        ("voice_rate", 1.0, 0.5, 2.0),
        ("voice_volume", 1.0, 0.0, 2.0),
        ("stroke_width", 1.5, 0.0, 10.0),
    ] {
        let raw = get_or(&values, field, &serde_json::json!(default)).clone();
        let number =
            py_float(&raw).ok_or_else(|| bad_request(&format!("{field} deve ser numérico.")))?;
        if !(minimum..=maximum).contains(&number) {
            return Err(bad_request(&format!(
                "{field} está fora do limite permitido."
            )));
        }
        profile.insert(field.to_string(), serde_json::json!(number));
    }

    let font_size_raw = get_or(&values, "font_size", &serde_json::json!(56)).clone();
    let font_size =
        py_int(&font_size_raw).ok_or_else(|| bad_request("font_size deve ser inteiro."))?;
    if !(12..=120).contains(&font_size) {
        return Err(bad_request("font_size está fora do limite permitido."));
    }
    profile.insert("font_size".to_string(), serde_json::json!(font_size));

    let subtitle_enabled = truthy(get_or(&values, "subtitle_enabled", &Value::Bool(true)));
    profile.insert(
        "subtitle_enabled".to_string(),
        Value::Bool(subtitle_enabled),
    );
    let subtitle_position = python_str(get_or(
        &values,
        "subtitle_position",
        &Value::String("bottom".to_string()),
    ));
    if !matches!(subtitle_position.as_str(), "bottom" | "center" | "top") {
        return Err(bad_request("Posição de legenda inválida."));
    }
    profile.insert(
        "subtitle_position".to_string(),
        Value::String(subtitle_position),
    );

    // `main.py`'s `CHANNEL_PROFILE_COLORS` is a 2-element `set`, whose Python iteration order
    // depends on the interpreter's string-hash seed (randomized per process unless
    // `PYTHONHASHSEED` is fixed), not on insertion order - confirmed against the recording to
    // be `stroke_color` then `text_fore_color` for the one process every recorded case and
    // held-out check in this repo runs against (`diff` flagged every successful call's result
    // key order until this was swapped to match). If this crate is ever re-recorded under a
    // different hash seed, re-check this order the same way.
    for (field, default) in [("stroke_color", "#000000"), ("text_fore_color", "#FFFFFF")] {
        let default_value = Value::String(default.to_string());
        let raw = get_or(&values, field, &default_value);
        let text = python_str(raw).to_uppercase();
        if !HEX_COLOR_PATTERN.is_match(&text) {
            return Err(bad_request(&format!(
                "{field} deve usar a cor hexadecimal #RRGGBB."
            )));
        }
        profile.insert(field.to_string(), Value::String(text));
    }

    Ok(Value::Object(profile))
}

/// Port of `normalize_visual_guides` (`services/channels.py:212`).
pub fn normalize_visual_guides(value: Value) -> Result<Value, String> {
    let Value::Object(map) = &value else {
        return Err(bad_request("Envie apenas os guias visuais short e long."));
    };
    if map.keys().any(|k| k != "short" && k != "long") {
        return Err(bad_request("Envie apenas os guias visuais short e long."));
    }
    let mut result = serde_json::Map::new();
    for format in ["short", "long"] {
        let guide = map.get(format);
        let text = match guide {
            None => "",
            Some(Value::String(s)) => s.as_str(),
            Some(_) => {
                return Err(bad_request(
                    "Cada guia visual deve ter até 2.000 caracteres.",
                ));
            }
        };
        if text.chars().count() > 2000 {
            return Err(bad_request(
                "Cada guia visual deve ter até 2.000 caracteres.",
            ));
        }
        result.insert(format.to_string(), Value::String(text.trim().to_string()));
    }
    Ok(Value::Object(result))
}

/// Port of `tiktok_account` (`services/channels.py:326`).
pub fn tiktok_account(payload: Value) -> Result<Option<Value>, String> {
    require_dict(&payload)?;
    let profile = match payload.get("profile") {
        Some(v) if truthy(v) => v,
        _ => &payload,
    };
    require_dict(profile)?;
    let social_accounts = profile.get("social_accounts");
    if let Some(v) = social_accounts.filter(|v| truthy(v)) {
        require_dict(v)?;
    }
    let account = social_accounts
        .filter(|v| truthy(v))
        .and_then(|v| v.get("tiktok"));
    Ok(match account {
        Some(Value::Object(map)) if !map.is_empty() => Some(Value::Object(map.clone())),
        _ => None,
    })
}

/// Port of `youtube_description` (`services/channels.py:332`).
pub fn youtube_description(metadata: Value) -> Result<String, String> {
    let description_val = subscript_str_key(&metadata, "description")?;
    let is_short = metadata.get("format").and_then(Value::as_str) == Some("short");
    let description = match description_val {
        Value::String(s) => s.clone(),
        other => {
            let type_name = py_type_name(other);
            // `format == "short"` is checked first, so a non-`str` description fails on
            // `.lower()` there; otherwise it fails on the `[:5000]` slice.
            return Err(if is_short {
                format!("AttributeError: '{type_name}' object has no attribute 'lower'")
            } else {
                format!("TypeError: '{type_name}' object is not subscriptable")
            });
        }
    };
    let description = if is_short && !description.to_lowercase().contains("#shorts") {
        format!("{description}\n\n#Shorts").trim().to_string()
    } else {
        description
    };
    Ok(description.chars().take(5000).collect())
}

/// Port of `map_upload_post_status` (`services/channels.py:398`).
///
/// Positions 2 and 3 keep whatever JSON type `post_url`/`post_id`/`message` actually carry:
/// the original never calls `str()` on them (unlike `services/turbo.py`'s `map_turbo_state`,
/// which does for its `error` field), so a non-string value there must come back unconverted.
pub fn map_upload_post_status(payload: Value) -> Result<(String, Value, Value), String> {
    require_dict(&payload)?;
    let status = payload
        .get("status")
        .map(python_str)
        .unwrap_or_default()
        .to_lowercase();
    let result = payload
        .get("results")
        .and_then(Value::as_array)
        .and_then(|items| {
            items
                .iter()
                .find(|item| item.get("platform").and_then(Value::as_str) == Some("tiktok"))
        })
        .cloned()
        .unwrap_or(Value::Object(serde_json::Map::new()));

    if status == "completed" {
        let post_url = result.get("post_url").filter(|v| truthy(v));
        let post_id = result.get("post_id").filter(|v| truthy(v));
        let value = post_url.or(post_id).cloned().unwrap_or(Value::Null);
        return Ok(("published".to_string(), value, Value::Null));
    }
    if matches!(status.as_str(), "failed" | "not_found") {
        let message = result
            .get("message")
            .filter(|v| truthy(v))
            .or_else(|| payload.get("message").filter(|v| truthy(v)))
            .cloned()
            .unwrap_or_else(|| Value::String("Falha ao publicar no TikTok".to_string()));
        return Ok(("failed".to_string(), Value::Null, message));
    }
    Ok(("processing".to_string(), Value::Null, Value::Null))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn clean_language_falls_back_on_a_bad_tag() {
        assert_eq!(clean_language("en-US".to_string()).unwrap(), "en-US");
        assert_eq!(clean_language("not a tag!".to_string()).unwrap(), "pt-BR");
        assert_eq!(clean_language(String::new()).unwrap(), "pt-BR");
    }

    #[test]
    fn default_voice_picks_by_language_prefix() {
        assert_eq!(
            default_voice_for_language("en-US".to_string()).unwrap(),
            "en-US-JennyNeural"
        );
        assert_eq!(
            default_voice_for_language("xx-YY".to_string()).unwrap(),
            "pt-BR-FranciscaNeural"
        );
    }

    #[test]
    fn video_profile_orders_keys_like_the_dict_literal_spread() {
        let short =
            video_profile_from_settings("short".to_string(), serde_json::json!({})).unwrap();
        let keys: Vec<&String> = short.as_object().unwrap().keys().collect();
        assert_eq!(keys[0], "paragraph_number");
        assert_eq!(keys[1], "video_count");
        assert_eq!(keys.last().unwrap().as_str(), "bgm_volume");

        let long = video_profile_from_settings("long".to_string(), serde_json::json!({})).unwrap();
        let keys: Vec<&String> = long.as_object().unwrap().keys().collect();
        assert_eq!(keys[0], "target_minutes");
        assert_eq!(long["video_clip_duration"], serde_json::json!(6));
    }

    #[test]
    fn normalize_channel_profile_rejects_out_of_range_values() {
        assert!(normalize_channel_profile(serde_json::json!({"voice_rate": 9.0}), true).is_err());
        assert!(normalize_channel_profile(serde_json::json!(null), true).is_err());
        let ok = normalize_channel_profile(serde_json::json!({}), true).unwrap();
        assert_eq!(ok["language"], "pt-BR");
        assert_eq!(ok["voice_name"], "pt-BR-FranciscaNeural");
    }

    #[test]
    fn normalize_visual_guides_trims_and_rejects_unknown_keys() {
        let ok = normalize_visual_guides(serde_json::json!({"short": "  hi  "})).unwrap();
        assert_eq!(ok["short"], "hi");
        assert_eq!(ok["long"], "");
        assert!(normalize_visual_guides(serde_json::json!({"other": "x"})).is_err());
    }

    #[test]
    fn tiktok_account_reads_the_nested_social_account() {
        let payload = serde_json::json!({"profile": {"social_accounts": {"tiktok": {"id": 1}}}});
        assert_eq!(
            tiktok_account(payload).unwrap(),
            Some(serde_json::json!({"id": 1}))
        );
        assert_eq!(tiktok_account(serde_json::json!({})).unwrap(), None);
    }

    #[test]
    fn youtube_description_appends_shorts_tag_only_for_shorts() {
        let short =
            youtube_description(serde_json::json!({"description": "hi", "format": "short"}))
                .unwrap();
        assert!(short.contains("#Shorts"));
        let long = youtube_description(serde_json::json!({"description": "hi", "format": "long"}))
            .unwrap();
        assert_eq!(long, "hi");
    }

    #[test]
    fn map_upload_post_status_branches() {
        assert_eq!(
            map_upload_post_status(serde_json::json!({"status": "completed", "results": [{"platform": "tiktok", "post_url": "u"}]})).unwrap(),
            ("published".to_string(), serde_json::json!("u"), Value::Null)
        );
        assert_eq!(
            map_upload_post_status(serde_json::json!({"status": "failed"})).unwrap(),
            (
                "failed".to_string(),
                Value::Null,
                serde_json::json!("Falha ao publicar no TikTok")
            )
        );
        assert_eq!(
            map_upload_post_status(serde_json::json!({"status": "queued"})).unwrap(),
            ("processing".to_string(), Value::Null, Value::Null)
        );
    }
}

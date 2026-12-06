//! The Rust port of `scripts.py`.
//!
//! Replace each `unimplemented!` with the port of the source function. Return `Err` where
//! the source throws or raises: the caller gets an error there too. After changing a
//! signature, run `rust-anything refresh` to regenerate the bindings. `rust-anything diff` checks
//! behavior against what the source recorded.

#![forbid(unsafe_code)]

use regex::Regex;
use std::sync::LazyLock;

const SHORT_MIN_SECONDS: f64 = 60.0;
const WORDS_PER_MINUTE: i64 = 150;
const MAX_VISUAL_TERMS: i64 = 80;

/// `SHORT_TARGET_SECONDS` from `gateway/main.py`: `{4: 60, 5: 75, 6: 90}`, default to the
/// largest value (90) for any other paragraph count, same as Python's `dict.get(key, default)`.
fn short_target_seconds(paragraph_number: i64) -> f64 {
    match paragraph_number {
        4 => 60.0,
        5 => 75.0,
        6 => 90.0,
        _ => 90.0,
    }
}

/// Python's `round(x)` with no `ndigits`: round-half-to-even, not Rust's round-half-away-from-zero.
fn python_round0(x: f64) -> i64 {
    let floor = x.floor();
    let diff = x - floor;
    let rounded = if diff > 0.5 || (diff == 0.5 && (floor as i64) % 2 != 0) {
        floor + 1.0
    } else {
        floor
    };
    rounded as i64
}

/// `python_round0`, kept as `f64` for a value that may exceed `i64`'s range (see `int_value`).
/// Checks parity with `%` on the `f64` itself rather than casting to `i64` first: every double
/// at this magnitude is already an even integer (its mantissa can't express the low bit), so
/// the half-to-even tie never actually applies there, but the cast alone would overflow.
fn python_round0_exact(x: f64) -> f64 {
    let floor = x.floor();
    let diff = x - floor;
    if diff > 0.5 || (diff == 0.5 && floor % 2.0 != 0.0) {
        floor + 1.0
    } else {
        floor
    }
}

/// Python's `math.ceil(x)`: raises on NaN/infinity instead of Rust's `f64::ceil`, which just
/// returns NaN/infinity back. Kept as `f64`, not cast to `i64`, since the result can exceed
/// `i64`'s range (see `int_value`) - `math.ceil`/`math.floor` on a finite
/// float always return an exact integer value, just not necessarily one `i64` can hold.
fn python_ceil(x: f64) -> Result<f64, String> {
    if x.is_nan() {
        return Err("ValueError: cannot convert float NaN to integer".to_string());
    }
    if x.is_infinite() {
        return Err("OverflowError: cannot convert float infinity to integer".to_string());
    }
    Ok(x.ceil())
}

/// Python's `math.floor(x)`, see `python_ceil`.
fn python_floor(x: f64) -> Result<f64, String> {
    if x.is_nan() {
        return Err("ValueError: cannot convert float NaN to integer".to_string());
    }
    if x.is_infinite() {
        return Err("OverflowError: cannot convert float infinity to integer".to_string());
    }
    Ok(x.floor())
}

/// An exact-integer `f64` (as `python_ceil`/`python_floor` and `python_round0` produce) as the
/// JSON value Python's unbounded `int` would be: a plain number within `i64`'s range, or the
/// same `{"$int": "<decimal>"}` marker the recording uses for one beyond it. `{:.0}` on an
/// already-integral `f64` prints its exact value (Rust's fixed-precision float formatting is
/// exact, not shortest-round-trip), matching `int(x)` on the same double digit for digit.
fn int_value(x: f64) -> serde_json::Value {
    if x.abs() < i64::MAX as f64 {
        serde_json::json!(x as i64)
    } else {
        serde_json::json!({ "$int": format!("{x:.0}") })
    }
}

/// Python's `max(a, b)` as a 2-argument call: keeps `a` whenever `b > a` is false, which
/// (unlike Rust's `f64::max`) includes the case where either side is NaN - `max(nan, 0.1)`
/// returns `nan` in Python, not `0.1`. Only matters when `a`/`b` can be NaN.
fn python_max2(a: f64, b: f64) -> f64 {
    if b > a { b } else { a }
}

fn py_int_from_f64(f: f64) -> Result<i64, String> {
    if f.is_nan() {
        return Err("ValueError: cannot convert float NaN to integer".to_string());
    }
    if f.is_infinite() {
        return Err("OverflowError: cannot convert float infinity to integer".to_string());
    }
    Ok(f.trunc() as i64)
}

/// Python's `int(target)` for the ambiguous `int | number` `target` parameter: identity for an
/// already-int value, truncate-toward-zero for a float (raising for NaN/infinity, same as
/// Python), and for a huge int (`$int` marker) clamp to the `i64` range - fine here since the
/// only use is a dict-key lookup against the small keys `{4, 5, 6}`, which a clamped value still
/// correctly misses.
fn py_int(v: &serde_json::Value) -> Result<i64, String> {
    use serde_json::Value;
    match v {
        Value::Number(n) => {
            if let Some(i) = n.as_i64() {
                Ok(i)
            } else if let Some(u) = n.as_u64() {
                Ok(i64::try_from(u).unwrap_or(i64::MAX))
            } else {
                py_int_from_f64(n.as_f64().unwrap_or(f64::NAN))
            }
        }
        Value::Object(o) => {
            if let Some(s) = o.get("$int").and_then(Value::as_str) {
                return Ok(s
                    .parse::<i128>()
                    .map(|v| v.clamp(i64::MIN as i128, i64::MAX as i128) as i64)
                    .unwrap_or(i64::MAX));
            }
            if let Some(s) = o.get("$num").and_then(Value::as_str) {
                let f = match s {
                    "Infinity" => f64::INFINITY,
                    "-Infinity" => f64::NEG_INFINITY,
                    "-0" => -0.0,
                    _ => f64::NAN,
                };
                return py_int_from_f64(f);
            }
            Err(
                "TypeError: int() argument must be a string, a bytes-like object or a real number"
                    .to_string(),
            )
        }
        _ => Err(
            "TypeError: int() argument must be a string, a bytes-like object or a real number"
                .to_string(),
        ),
    }
}

/// Python's `float(target)` for the same ambiguous parameter: unlike `int()`, never raises for
/// NaN/infinity, it just carries them through.
fn py_float(v: &serde_json::Value) -> Result<f64, String> {
    use serde_json::Value;
    match v {
        Value::Number(n) => Ok(n.as_f64().unwrap_or(f64::NAN)),
        Value::Object(o) => {
            if let Some(s) = o.get("$int").and_then(Value::as_str) {
                return Ok(s.parse::<f64>().unwrap_or(f64::NAN));
            }
            if let Some(s) = o.get("$num").and_then(Value::as_str) {
                return Ok(match s {
                    "Infinity" => f64::INFINITY,
                    "-Infinity" => f64::NEG_INFINITY,
                    "-0" => -0.0,
                    _ => f64::NAN,
                });
            }
            Err("TypeError: float() argument must be a string or a real number".to_string())
        }
        _ => Err("TypeError: float() argument must be a string or a real number".to_string()),
    }
}

/// Python's `%g`-family float formatting (`f"{x:g}"`): 6 significant digits, general format,
/// trailing zeros and a trailing decimal point trimmed. `short_script_prompt`'s seconds values
/// stay well inside the fixed-notation range (exponent in `[-4, 6)`), so scientific notation
/// is not handled here.
fn python_format_g(x: f64) -> String {
    if x == 0.0 {
        return "0".to_string();
    }
    let precision = 6i32;
    let exp = x.abs().log10().floor() as i32;
    let decimals = (precision - 1 - exp).max(0) as usize;
    let mut s = format!("{x:.decimals$}");
    if s.contains('.') {
        while s.ends_with('0') {
            s.pop();
        }
        if s.ends_with('.') {
            s.pop();
        }
    }
    s
}

/// Port of `writing_brief("short")` from `gateway/editorial_quality.py`, duplicated here (not
/// shared as a crate dependency - see RULES.md) because `short_script_prompt` calls it.
fn writing_brief_short() -> String {
    let structure = "Abra na primeira frase com uma situação concreta, contraste ou pergunta específica; \
        entregue a resposta prometida antes do final. Desenvolva uma ideia central, com exemplo \
        visual e consequência. Termine com uma conclusão útil, sem repetir a abertura.";
    format!(
        "{structure} Escreva para ser ouvido: uma ideia por frase, variação de ritmo, pausas por \
        pontuação e vocabulário natural no idioma do canal. Prefira frases curtas sem deixar o texto \
        telegráfico. Escreva números, unidades e siglas na forma falada quando isso evitar ambiguidade \
        de pronúncia, preservando seu significado. Não inclua SSML nem instruções de entonação no texto. \
        Evite saudações genéricas, enchimento, promessas exageradas e pedidos repetidos para seguir o canal. \
        Não invente estatísticas, estudos, citações, fontes ou acontecimentos recentes; qualifique \
        incertezas e não apresente ficção ou metáfora como fato. Cada trecho deve acrescentar algo \
        e sugerir uma situação que possa ser mostrada. Respeite o estilo e as instruções do canal. \
        Revise ortografia, acentuação, gramática, concordância e pontuação no idioma solicitado; \
        faça uma revisão final em voz alta e prefira formas naturais e inequívocas para a narração."
    )
}

/// The inverse of `int_value`, saturating: reads back a plain number, or clamps a `{"$int":
/// "<decimal>"}` marker to `i64::MIN`/`MAX` by its sign. Used only where the exported return
/// type is `i64` itself (`short_script_max_words`/`short_script_min_words`) and so cannot
/// represent the exact value beyond that range either - an accepted `int-beyond-i64` limitation
/// (known-diffs.jsonl), unlike `script_duration_budget`'s own `Value` result (via `int_value`)
/// or `short_script_prompt`'s `String` one (via `value_as_int_display` below).
fn value_as_i64_saturating(v: &serde_json::Value) -> i64 {
    if let Some(i) = v.as_i64() {
        return i;
    }
    if let Some(s) = v.get("$int").and_then(serde_json::Value::as_str) {
        return if s.starts_with('-') {
            i64::MIN
        } else {
            i64::MAX
        };
    }
    0
}

/// The exact digits Python's f-string `{n}` would interpolate for a `script_duration_budget`
/// result field's (possibly huge) int: a plain number's digits, or a `{"$int": "<decimal>"}`
/// marker's digits unchanged.
fn value_as_int_display(v: &serde_json::Value) -> String {
    if let Some(i) = v.as_i64() {
        return i.to_string();
    }
    if let Some(s) = v.get("$int").and_then(serde_json::Value::as_str) {
        return s.to_string();
    }
    "0".to_string()
}

/// Port of `short_script_max_words` (`scripts.py:13`).
///
/// `voice_rate` defaults to `1.0` in the source.
///
/// `voice_name` defaults to `""` in the source.
pub fn short_script_max_words(
    paragraph_number: i64,
    voice_rate: f64,
    voice_name: String,
) -> Result<i64, String> {
    let budget = script_duration_budget(
        "short".to_string(),
        serde_json::Value::from(paragraph_number),
        Some(voice_rate),
        voice_name,
    )?;
    Ok(value_as_i64_saturating(&budget["maximum_words"]))
}

/// Port of `short_script_min_words` (`scripts.py:17`).
///
/// `paragraph_number` defaults to `4` in the source.
///
/// `voice_rate` defaults to `1.0` in the source.
///
/// `voice_name` defaults to `""` in the source.
pub fn short_script_min_words(
    paragraph_number: i64,
    voice_rate: f64,
    voice_name: String,
) -> Result<i64, String> {
    let budget = script_duration_budget(
        "short".to_string(),
        serde_json::Value::from(paragraph_number),
        Some(voice_rate),
        voice_name,
    )?;
    Ok(value_as_i64_saturating(&budget["minimum_words"]))
}

/// Port of `script_duration_budget` (`scripts.py:21`).
///
/// `voice_rate` defaults to `1.0` in the source.
///
/// `voice_name` defaults to `""` in the source.
///
/// `voice_rate` is `Option<f64>`, not `f64` like every other port's `voice_rate`: Python
/// tolerates an explicit `None` here right up until it is actually used in arithmetic (the
/// source's own `if format == ... elif ... else: raise` checks `format` - and, for "short",
/// calls `int(target)` - before `voice_rate` is touched at all). A plain `f64` parameter would
/// have PyO3 reject a `None` argument before this function's body ever runs, which is wrong
/// whenever the `format`/`target` branch raises first. See RULES.md.
pub fn script_duration_budget(
    format: String,
    target: serde_json::Value,
    voice_rate: Option<f64>,
    voice_name: String,
) -> Result<serde_json::Value, String> {
    let (target_seconds, minimum_seconds, maximum_seconds) = match format.as_str() {
        "short" => {
            let key = py_int(&target)?;
            let target_seconds = short_target_seconds(key);
            let minimum_seconds = SHORT_MIN_SECONDS.max(target_seconds * 0.9);
            let maximum_seconds = 90.0_f64.min(target_seconds * 1.1);
            (target_seconds, minimum_seconds, maximum_seconds)
        }
        "long" => {
            let target_seconds = py_float(&target)? * 60.0;
            (target_seconds, target_seconds * 0.85, target_seconds)
        }
        other => return Err(format!("ValueError: Formato de roteiro inválido: {other}")),
    };
    let words_per_minute = voice_words_per_minute(voice_name)? as f64;
    let voice_rate = voice_rate.ok_or_else(|| {
        "TypeError: unsupported operand type(s) for *: 'float' and 'NoneType'".to_string()
    })?;
    let minimum_words = python_ceil(minimum_seconds * words_per_minute * voice_rate / 60.0)?;
    let maximum_words = python_floor(maximum_seconds * words_per_minute * voice_rate / 60.0)?;
    if minimum_words > maximum_words {
        return Err("gateway.services.scripts.HTTPException: 422: A duração e a velocidade de voz não permitem uma faixa de roteiro válida.".to_string());
    }
    let target_words = python_round0_exact((minimum_words + maximum_words) / 2.0);
    Ok(serde_json::json!({
        "target_seconds": target_seconds,
        "minimum_seconds": minimum_seconds,
        "maximum_seconds": maximum_seconds,
        "minimum_words": int_value(minimum_words),
        "maximum_words": int_value(maximum_words),
        "target_words": int_value(target_words),
    }))
}

/// Port of `short_script_prompt` (`scripts.py:45`).
///
/// `voice_rate` defaults to `1.0` in the source.
///
/// `voice_name` defaults to `""` in the source.
pub fn short_script_prompt(
    script_prompt: String,
    paragraph_number: i64,
    voice_rate: f64,
    voice_name: String,
) -> Result<String, String> {
    let budget = script_duration_budget(
        "short".to_string(),
        serde_json::Value::from(paragraph_number),
        Some(voice_rate),
        voice_name,
    )?;
    let min_s = budget["minimum_seconds"].as_f64().unwrap_or(0.0);
    let max_s = budget["maximum_seconds"].as_f64().unwrap_or(0.0);
    let min_w = value_as_int_display(&budget["minimum_words"]);
    let max_w = value_as_int_display(&budget["maximum_words"]);
    let length_rule = format!(
        "A narração deve durar entre {} e {} segundos (alvo {} s), com {min_w} a {max_w} palavras na voz selecionada.",
        python_format_g(min_s),
        python_format_g(max_s),
        python_format_g((min_s + max_s) / 2.0),
    );
    let custom = script_prompt.trim();
    let brief = writing_brief_short();
    let parts: [&str; 3] = [custom, length_rule.as_str(), brief.as_str()];
    Ok(parts
        .into_iter()
        .filter(|part| !part.is_empty())
        .collect::<Vec<_>>()
        .join("\n"))
}

/// Finds the last sentence-ending punctuation (`.`, `!`, `?`) in `s`, same as Python's
/// `re.search(r"^(.*[.!?])[^.!?]*$", s, re.DOTALL)`: `.*` is greedy, so it backs up to the
/// rightmost occurrence.
fn trim_to_last_sentence(s: &str) -> Option<&str> {
    let idx = s.rfind(['.', '!', '?'])?;
    Some(&s[..=idx])
}

/// Python's `words[:max_words]` slice semantics for a possibly-negative `max_words`.
fn python_slice_end(len: usize, max_words: i64) -> usize {
    if max_words < 0 {
        (len as i64 + max_words).max(0) as usize
    } else {
        (max_words as usize).min(len)
    }
}

/// Port of `trim_to_words` (`scripts.py:58`).
pub fn trim_to_words(script: String, max_words: i64) -> Result<String, String> {
    let words: Vec<&str> = script.split_whitespace().collect();
    if words.len() as i64 <= max_words {
        return Ok(script.trim().to_string());
    }
    let end = python_slice_end(words.len(), max_words);
    let truncated = words[..end].join(" ");
    let result = trim_to_last_sentence(&truncated).unwrap_or(&truncated);
    Ok(result.trim().to_string())
}

static CODE_FENCE_RE: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"(?m)^\s*```[^\n]*$").expect("valid regex"));
static MARKDOWN_LINK_RE: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"\[([^\]]+)\]\(https?://[^)]+\)").expect("valid regex"));
static STAGE_DIRECTION_RE: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r"(?i)\[(?:pausa|pause|música|music|sfx|cena|scene)(?:\s*[:\-][^\]]*)?\]")
        .expect("valid regex")
});
static LINE_PREFIX_RE: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"^\s*(#+|[-*•]|\d+[.)])\s+").expect("valid regex"));

/// Python's `str.splitlines()`: splits on every Unicode line boundary Python recognizes, not
/// just `\n`/`\r\n` like Rust's `str::lines()`.
fn python_splitlines(s: &str) -> Vec<&str> {
    let mut result = Vec::new();
    let mut start = 0usize;
    let chars: Vec<(usize, char)> = s.char_indices().collect();
    let mut i = 0usize;
    while i < chars.len() {
        let (idx, ch) = chars[i];
        let is_boundary = matches!(
            ch,
            '\n' | '\r'
                | '\u{0b}'
                | '\u{0c}'
                | '\u{1c}'
                | '\u{1d}'
                | '\u{1e}'
                | '\u{85}'
                | '\u{2028}'
                | '\u{2029}'
        );
        if is_boundary {
            result.push(&s[start..idx]);
            if ch == '\r' && chars.get(i + 1).map(|&(_, c)| c) == Some('\n') {
                i += 1;
            }
            start = chars.get(i + 1).map(|&(j, _)| j).unwrap_or(s.len());
        }
        i += 1;
    }
    if start < s.len() {
        result.push(&s[start..]);
    }
    result
}

/// Port of `clean_narration` (`scripts.py:112`).
pub fn clean_narration(text: String) -> Result<String, String> {
    let text = CODE_FENCE_RE.replace_all(&text, "");
    let text = MARKDOWN_LINK_RE.replace_all(&text, "$1");
    let text = STAGE_DIRECTION_RE.replace_all(&text, "");
    let lines: Vec<String> = python_splitlines(&text)
        .into_iter()
        .map(|line| {
            LINE_PREFIX_RE
                .replace(line, "")
                .replace("**", "")
                .trim()
                .to_string()
        })
        .filter(|line| !line.is_empty())
        .collect();
    Ok(lines.join("\n"))
}

/// Port of `long_script_tokens` (`scripts.py:121`).
pub fn long_script_tokens(words: i64, ceiling: i64) -> Result<i64, String> {
    let rounded = python_round0(words as f64 * 1.8);
    Ok(ceiling.min(rounded.max(768)))
}

/// Port of `split_script` (`scripts.py:285`).
pub fn split_script(script: String, parts: i64) -> Result<Vec<String>, String> {
    let words: Vec<&str> = script.split_whitespace().collect();
    if parts <= 1 || words.is_empty() {
        let trimmed = script.trim();
        return Ok(if trimmed.is_empty() {
            vec![]
        } else {
            vec![trimmed.to_string()]
        });
    }
    let parts = (parts as usize).min(words.len());
    let chunk = words.len().div_ceil(parts);
    let mut out = Vec::new();
    let mut i = 0;
    while i < words.len() {
        let end = (i + chunk).min(words.len());
        out.push(words[i..end].join(" "));
        i += chunk;
    }
    Ok(out)
}

/// Port of `voice_words_per_minute` (`scripts.py:296`).
///
/// `voice_name` defaults to `""` in the source.
pub fn voice_words_per_minute(voice_name: String) -> Result<i64, String> {
    // Approximates Python's `str.casefold()` with `to_lowercase()`: close for this ASCII-only
    // voice name, but not a full casefold in general (see RULES.md).
    Ok(if voice_name.to_lowercase() == "en-us-jennyneural" {
        170
    } else {
        WORDS_PER_MINUTE
    })
}

/// Port of `narration_seconds` (`scripts.py:301`).
///
/// `voice_rate` defaults to `1.0` in the source.
///
/// `voice_name` defaults to `""` in the source.
pub fn narration_seconds(
    script: String,
    voice_rate: f64,
    voice_name: String,
) -> Result<f64, String> {
    let word_count = script.split_whitespace().count() as f64;
    let words_per_minute = voice_words_per_minute(voice_name)? as f64;
    Ok(word_count / (words_per_minute / 60.0) / python_max2(voice_rate, 0.1))
}

/// Port of `visual_term_count` (`scripts.py:305`).
///
/// `voice_rate` defaults to `1.0` in the source.
pub fn visual_term_count(
    script: String,
    clip_seconds: f64,
    voice_rate: f64,
) -> Result<i64, String> {
    if clip_seconds <= 0.0 {
        return Err(
            "gateway.services.scripts.HTTPException: 422: A duração de cada clipe deve ser maior que zero.".to_string(),
        );
    }
    let seconds = narration_seconds(script, voice_rate, String::new())?;
    let slots = python_ceil(seconds / clip_seconds)?.max(1.0) as i64;
    if slots > MAX_VISUAL_TERMS {
        return Err(format!(
            "gateway.services.scripts.HTTPException: 422: A duração escolhida exige {slots} buscas de filmagens, acima do limite de {MAX_VISUAL_TERMS}. Aumente a duração de cada clipe ou reduza a duração do vídeo."
        ));
    }
    Ok(slots)
}

//! Python bindings for `scripts.py`: generated from the signatures in `port.rs` by rust-anything.
//! Regenerate with `rust-anything refresh` after changing them.

#![allow(clippy::too_many_arguments)]
// Without the module (a front door links the crate as a plain library) nothing calls these.
#![cfg_attr(not(feature = "python-module"), allow(dead_code, unused_imports))]

use pyo3::prelude::*;

pub mod js;
pub mod port;
pub mod pyconv;
pub mod pynum;

#[allow(unused_imports)]
use pynum::Num;

fn error(message: String) -> PyErr {
    use pyo3::exceptions as e;
    const ORIGINAL_PACKAGES: &[&str] = &["gateway"];
    /// The subclass that prints the message, made once per original class and kept, so every raise
    /// of the class gives the same type. It pickles through `_unpickled_error`, since pickle looks the
    /// name up and finds the original.
    fn printing<'py>(
        py: Python<'py>,
        class: &Bound<'py, pyo3::types::PyType>,
        base_str: &Bound<'py, PyAny>,
    ) -> Option<Bound<'py, pyo3::types::PyType>> {
        static MADE: pyo3::sync::PyOnceLock<Py<pyo3::types::PyDict>> =
            pyo3::sync::PyOnceLock::new();
        let made = MADE
            .get_or_init(py, || pyo3::types::PyDict::new(py).unbind())
            .bind(py);
        if let Ok(Some(found)) = made.get_item(class) {
            return found.cast_into().ok();
        }
        let attrs = pyo3::types::PyDict::new(py);
        attrs.set_item("__str__", base_str).ok()?;
        for key in ["__module__", "__qualname__", "__doc__"] {
            attrs.set_item(key, class.getattr(key).ok()?).ok()?;
        }
        static REDUCE: pyo3::sync::PyOnceLock<Option<Py<PyAny>>> = pyo3::sync::PyOnceLock::new();
        let reduce = REDUCE.get_or_init(py, || {
            let rebuild = NATIVE.get(py)?.bind(py).getattr("_unpickled_error").ok()?;
            let globals = pyo3::types::PyDict::new(py);
            py.run(
                cr"
def make(rebuild):
    def __reduce__(self):
        kind = f'{type(self).__module__}.{type(self).__name__}'
        state = getattr(self, '__dict__', None)
        return (rebuild, (kind, str(self)), state) if state else (rebuild, (kind, str(self)))
    return __reduce__
",
                Some(&globals),
                None,
            )
            .ok()?;
            Some(
                globals
                    .get_item("make")
                    .ok()??
                    .call1((rebuild,))
                    .ok()?
                    .unbind(),
            )
        });
        if let Some(reduce) = reduce {
            attrs.set_item("__reduce__", reduce.bind(py)).ok()?;
        }
        let built = py
            .import("builtins")
            .ok()?
            .getattr("type")
            .ok()?
            .call1((class.name().ok()?, (class,), attrs))
            .ok()?;
        let kept = made
            .call_method1("setdefault", (class, &built))
            .unwrap_or(built);
        kept.cast_into().ok()
    }
    /// The class made without running its `__init__`, for a constructor that takes other arguments
    /// than the message (or none): `__new__` keeps the message as the exception's `args`. A class
    /// whose own `__str__` reads what its `__init__` would have set is raised through a subclass of
    /// the same name and module that prints the message, so `except` on the class still catches it.
    fn without_init<'py>(
        py: Python<'py>,
        class: &Bound<'py, pyo3::types::PyType>,
        text: &str,
    ) -> Option<Bound<'py, PyAny>> {
        let builtins = py.import("builtins").ok()?;
        let base_str = builtins
            .getattr("BaseException")
            .ok()?
            .getattr("__str__")
            .ok()?;
        let target = if class.getattr("__str__").ok()?.is(&base_str) {
            class.clone()
        } else {
            printing(py, class, &base_str)?
        };
        let value = target.call_method1("__new__", (&target, text)).ok()?;
        // A `__new__` of the class's own may hand back another object: leave that one alone.
        if !value.is_instance(class).ok()? {
            return None;
        }
        // It may also drop its arguments: the message goes in `args` either way, through
        // `BaseException.args` itself, since the class may override `__setattr__`.
        builtins
            .getattr("BaseException")
            .ok()?
            .getattr("args")
            .ok()?
            .call_method1("__set__", (&value, (text,)))
            .ok()?;
        Some(value)
    }
    /// `Err("Kind: text")` for a `Kind` the match below does not know: a built-in exception's name or
    /// `package.module.Class`, called with the text, or made without its `__init__` when that takes
    /// other arguments. None when it names no `Exception` subclass or no instance can be made.
    fn named_error(kind: &str, text: &str) -> Option<PyErr> {
        Python::attach(|py| {
            // Each dotted part must be a Python identifier, by Python's own rules (`str.isidentifier`).
            let identifier = |part: &str| {
                pyo3::types::PyString::new(py, part)
                    .call_method0("isidentifier")
                    .and_then(|ok| ok.extract::<bool>())
                    .unwrap_or(false)
            };
            if !kind.split('.').all(identifier) {
                return None;
            }
            let (module, name) = kind.rsplit_once('.').unwrap_or(("builtins", kind));
            let target_mod = if module == "builtins" {
                py.import("builtins").ok()?.into_any()
            } else {
                let sys_modules = py.import("sys").ok()?.getattr("modules").ok()?;
                let top = module.split('.').next().unwrap_or(module);
                match sys_modules.get_item(module) {
                    Ok(loaded) => loaded,
                    Err(_) if ORIGINAL_PACKAGES.contains(&top) => {
                        py.import(module).ok()?.into_any()
                    }
                    Err(_) => return None,
                }
            };
            let class = target_mod.getattr(name).ok()?;
            let class = class.cast_into::<pyo3::types::PyType>().ok()?;
            if !class
                .is_subclass_of::<pyo3::exceptions::PyException>()
                .ok()?
            {
                return None;
            }
            let value = match class.call1((text,)) {
                Ok(value) if value.is_instance(&class).ok()? => value,
                _ => without_init(py, &class, text)?,
            };
            Some(PyErr::from_value(value))
        })
    }
    let (kind, text) = message.split_once(": ").unwrap_or(("", message.as_str()));
    let text = text.to_string();
    match kind {
        "TypeError" => e::PyTypeError::new_err(text),
        "KeyError" => e::PyKeyError::new_err(text),
        "IndexError" => e::PyIndexError::new_err(text),
        "OverflowError" => e::PyOverflowError::new_err(text),
        "ZeroDivisionError" => e::PyZeroDivisionError::new_err(text),
        "AttributeError" => e::PyAttributeError::new_err(text),
        "RuntimeError" => e::PyRuntimeError::new_err(text),
        "NotImplementedError" => e::PyNotImplementedError::new_err(text),
        "LookupError" => e::PyLookupError::new_err(text),
        "ArithmeticError" => e::PyArithmeticError::new_err(text),
        "UnicodeError" => e::PyUnicodeError::new_err(text),
        "ValueError" => e::PyValueError::new_err(text),
        _ => named_error(kind, &text).unwrap_or_else(|| e::PyValueError::new_err(message)),
    }
}

/// The native module, kept so `error()` can name `_unpickled_error` for pickle.
static NATIVE: pyo3::sync::PyOnceLock<Py<PyModule>> = pyo3::sync::PyOnceLock::new();

/// What unpickling (or copying) an error of an original class calls: the error `error()` raises
/// for `kind: text`.
#[pyfunction]
#[pyo3(name = "_unpickled_error")]
fn unpickled_error(py: Python<'_>, kind: &str, text: &str) -> Py<PyAny> {
    error(format!("{kind}: {text}"))
        .value(py)
        .clone()
        .into_any()
        .unbind()
}

mod py_str {
    use pyo3::prelude::*;
    use pyo3::types::PyString;

    fn lone(obj: &Bound<'_, PyAny>) -> bool {
        obj.is_instance_of::<PyString>() && obj.extract::<String>().is_err()
    }

    fn refused(name: &str) -> PyErr {
        pyo3::exceptions::PyTypeError::new_err(format!(
            "argument '{name}': str holds a lone surrogate, which a Rust String cannot hold"
        ))
    }

    #[allow(dead_code)]
    fn one(obj: &Bound<'_, PyAny>, name: &str) -> PyResult<String> {
        obj.extract::<String>()
            .map_err(|e| if lone(obj) { refused(name) } else { e })
    }

    #[allow(dead_code)]
    fn optional(obj: &Bound<'_, PyAny>, name: &str) -> PyResult<Option<String>> {
        if obj.is_none() {
            Ok(None)
        } else {
            one(obj, name).map(Some)
        }
    }

    #[allow(dead_code)]
    fn list(obj: &Bound<'_, PyAny>, name: &str) -> PyResult<Vec<String>> {
        obj.extract::<Vec<String>>().map_err(|e| {
            let holds_lone = !obj.is_instance_of::<PyString>()
                && obj
                    .try_iter()
                    .is_ok_and(|items| items.flatten().any(|x| lone(&x)));
            if holds_lone { refused(name) } else { e }
        })
    }

    pub fn one_format(obj: &Bound<'_, PyAny>) -> PyResult<String> {
        one(obj, "format")
    }

    pub fn one_script(obj: &Bound<'_, PyAny>) -> PyResult<String> {
        one(obj, "script")
    }

    pub fn one_script_prompt(obj: &Bound<'_, PyAny>) -> PyResult<String> {
        one(obj, "script_prompt")
    }

    pub fn one_text(obj: &Bound<'_, PyAny>) -> PyResult<String> {
        one(obj, "text")
    }

    pub fn one_voice_name(obj: &Bound<'_, PyAny>) -> PyResult<String> {
        one(obj, "voice_name")
    }
}

fn short_script_max_words_inner(
    paragraph_number: i64,
    voice_rate: f64,
    voice_name: String,
) -> Result<i64, String> {
    let out = port::short_script_max_words(paragraph_number, voice_rate, voice_name)?;
    Ok(out)
}

/// `short_script_max_words`.
#[pyfunction]
#[pyo3(name = "short_script_max_words", signature = (paragraph_number, voice_rate=1.0, voice_name=String::from("")))]
fn short_script_max_words(
    paragraph_number: i64,
    voice_rate: f64,
    #[pyo3(from_py_with = crate::py_str::one_voice_name)] voice_name: String,
) -> PyResult<i64> {
    short_script_max_words_inner(paragraph_number, voice_rate, voice_name).map_err(error)
}

fn short_script_min_words_inner(
    paragraph_number: i64,
    voice_rate: f64,
    voice_name: String,
) -> Result<i64, String> {
    let out = port::short_script_min_words(paragraph_number, voice_rate, voice_name)?;
    Ok(out)
}

/// `short_script_min_words`.
#[pyfunction]
#[pyo3(name = "short_script_min_words", signature = (paragraph_number=4, voice_rate=1.0, voice_name=String::from("")))]
fn short_script_min_words(
    paragraph_number: i64,
    voice_rate: f64,
    #[pyo3(from_py_with = crate::py_str::one_voice_name)] voice_name: String,
) -> PyResult<i64> {
    short_script_min_words_inner(paragraph_number, voice_rate, voice_name).map_err(error)
}

fn script_duration_budget_inner(
    format: String,
    target: Bound<'_, PyAny>,
    voice_rate: Option<f64>,
    voice_name: String,
) -> Result<serde_json::Value, String> {
    let target: serde_json::Value = crate::pyconv::FromPy::from_py(&target)?;
    let out = port::script_duration_budget(format, target, voice_rate, voice_name)?;
    Ok(out)
}

/// `script_duration_budget`.
#[pyfunction]
#[pyo3(name = "script_duration_budget", signature = (format, target, voice_rate=1.0, voice_name=String::from("")))]
fn script_duration_budget(
    py: Python<'_>,
    #[pyo3(from_py_with = crate::py_str::one_format)] format: String,
    target: Bound<'_, PyAny>,
    voice_rate: Option<f64>,
    #[pyo3(from_py_with = crate::py_str::one_voice_name)] voice_name: String,
) -> PyResult<Py<PyAny>> {
    script_duration_budget_inner(format, target, voice_rate, voice_name)
        .map_err(error)
        .and_then(|v| crate::pyconv::ToPy::into_py(v, py))
}

fn short_script_prompt_inner(
    script_prompt: String,
    paragraph_number: i64,
    voice_rate: f64,
    voice_name: String,
) -> Result<String, String> {
    let out = port::short_script_prompt(script_prompt, paragraph_number, voice_rate, voice_name)?;
    Ok(out)
}

/// `short_script_prompt`.
#[pyfunction]
#[pyo3(name = "short_script_prompt", signature = (script_prompt, paragraph_number, voice_rate=1.0, voice_name=String::from("")))]
fn short_script_prompt(
    #[pyo3(from_py_with = crate::py_str::one_script_prompt)] script_prompt: String,
    paragraph_number: i64,
    voice_rate: f64,
    #[pyo3(from_py_with = crate::py_str::one_voice_name)] voice_name: String,
) -> PyResult<String> {
    short_script_prompt_inner(script_prompt, paragraph_number, voice_rate, voice_name)
        .map_err(error)
}

fn trim_to_words_inner(script: String, max_words: i64) -> Result<String, String> {
    let out = port::trim_to_words(script, max_words)?;
    Ok(out)
}

/// `trim_to_words`.
#[pyfunction]
#[pyo3(name = "trim_to_words", signature = (script, max_words))]
fn trim_to_words(
    #[pyo3(from_py_with = crate::py_str::one_script)] script: String,
    max_words: i64,
) -> PyResult<String> {
    trim_to_words_inner(script, max_words).map_err(error)
}

fn clean_narration_inner(text: String) -> Result<String, String> {
    let out = port::clean_narration(text)?;
    Ok(out)
}

/// `clean_narration`.
#[pyfunction]
#[pyo3(name = "clean_narration", signature = (text))]
fn clean_narration(
    #[pyo3(from_py_with = crate::py_str::one_text)] text: String,
) -> PyResult<String> {
    clean_narration_inner(text).map_err(error)
}

fn long_script_tokens_inner(words: i64, ceiling: i64) -> Result<i64, String> {
    let out = port::long_script_tokens(words, ceiling)?;
    Ok(out)
}

/// `long_script_tokens`.
#[pyfunction]
#[pyo3(name = "long_script_tokens", signature = (words, ceiling))]
fn long_script_tokens(words: i64, ceiling: i64) -> PyResult<i64> {
    long_script_tokens_inner(words, ceiling).map_err(error)
}

fn split_script_inner(script: String, parts: i64) -> Result<Vec<String>, String> {
    let out = port::split_script(script, parts)?;
    Ok(out)
}

/// `split_script`.
#[pyfunction]
#[pyo3(name = "split_script", signature = (script, parts))]
fn split_script(
    #[pyo3(from_py_with = crate::py_str::one_script)] script: String,
    parts: i64,
) -> PyResult<Vec<String>> {
    split_script_inner(script, parts).map_err(error)
}

fn voice_words_per_minute_inner(voice_name: String) -> Result<i64, String> {
    let out = port::voice_words_per_minute(voice_name)?;
    Ok(out)
}

/// `voice_words_per_minute`.
#[pyfunction]
#[pyo3(name = "voice_words_per_minute", signature = (voice_name=String::from("")))]
fn voice_words_per_minute(
    #[pyo3(from_py_with = crate::py_str::one_voice_name)] voice_name: String,
) -> PyResult<i64> {
    voice_words_per_minute_inner(voice_name).map_err(error)
}

fn narration_seconds_inner(
    script: String,
    voice_rate: f64,
    voice_name: String,
) -> Result<f64, String> {
    let out = port::narration_seconds(script, voice_rate, voice_name)?;
    Ok(out)
}

/// `narration_seconds`.
#[pyfunction]
#[pyo3(name = "narration_seconds", signature = (script, voice_rate=1.0, voice_name=String::from("")))]
fn narration_seconds(
    #[pyo3(from_py_with = crate::py_str::one_script)] script: String,
    voice_rate: f64,
    #[pyo3(from_py_with = crate::py_str::one_voice_name)] voice_name: String,
) -> PyResult<f64> {
    narration_seconds_inner(script, voice_rate, voice_name).map_err(error)
}

fn visual_term_count_inner(
    script: String,
    clip_seconds: f64,
    voice_rate: f64,
) -> Result<i64, String> {
    let out = port::visual_term_count(script, clip_seconds, voice_rate)?;
    Ok(out)
}

/// `visual_term_count`.
#[pyfunction]
#[pyo3(name = "visual_term_count", signature = (script, clip_seconds, voice_rate=1.0))]
fn visual_term_count(
    #[pyo3(from_py_with = crate::py_str::one_script)] script: String,
    clip_seconds: f64,
    voice_rate: f64,
) -> PyResult<i64> {
    visual_term_count_inner(script, clip_seconds, voice_rate).map_err(error)
}

#[cfg(feature = "python-module")]
#[pymodule]
#[pyo3(name = "_native")]
fn native_module(m: &Bound<'_, PyModule>) -> PyResult<()> {
    let _ = crate::NATIVE.set(m.py(), m.clone().unbind());
    m.add_function(wrap_pyfunction!(crate::unpickled_error, m)?)?;
    m.add_function(wrap_pyfunction!(crate::short_script_max_words, m)?)?;
    m.add_function(wrap_pyfunction!(crate::short_script_min_words, m)?)?;
    m.add_function(wrap_pyfunction!(crate::script_duration_budget, m)?)?;
    m.add_function(wrap_pyfunction!(crate::short_script_prompt, m)?)?;
    m.add_function(wrap_pyfunction!(crate::trim_to_words, m)?)?;
    m.add_function(wrap_pyfunction!(crate::clean_narration, m)?)?;
    m.add_function(wrap_pyfunction!(crate::long_script_tokens, m)?)?;
    m.add_function(wrap_pyfunction!(crate::split_script, m)?)?;
    m.add_function(wrap_pyfunction!(crate::voice_words_per_minute, m)?)?;
    m.add_function(wrap_pyfunction!(crate::narration_seconds, m)?)?;
    m.add_function(wrap_pyfunction!(crate::visual_term_count, m)?)?;
    Ok(())
}

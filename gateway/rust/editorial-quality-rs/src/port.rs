//! The Rust port of `editorial_quality.py`.

#![forbid(unsafe_code)]

use fancy_regex::Regex as FancyRegex;
use indexmap::IndexMap;
use serde_json::json;
use std::sync::OnceLock;

/// Port of `writing_brief` (`editorial_quality.py:8`).
pub fn writing_brief(format: String) -> Result<String, String> {
    let structure = if format == "short" {
        "Abra na primeira frase com uma situação concreta, contraste ou pergunta específica; "
            .to_string()
            + "entregue a resposta prometida antes do final. Desenvolva uma ideia central, com exemplo "
            + "visual e consequência. Termine com uma conclusão útil, sem repetir a abertura."
    } else {
        "Abra com a pergunta central e por que ela importa. Construa seções com novas informações, "
            .to_string()
            + "exemplos concretos e transições causais. Retome perguntas abertas e conclua com uma síntese útil."
    };
    Ok(structure
        + " Escreva para ser ouvido: uma ideia por frase, variação de ritmo, pausas por "
        + "pontuação e vocabulário natural no idioma do canal. Prefira frases curtas sem deixar o texto "
        + "telegráfico. Escreva números, unidades e siglas na forma falada quando isso evitar ambiguidade "
        + "de pronúncia, preservando seu significado. Não inclua SSML nem instruções de entonação no texto. "
        + "Evite saudações genéricas, enchimento, promessas exageradas e pedidos repetidos para seguir o canal. "
        + "Não invente estatísticas, estudos, citações, fontes ou acontecimentos recentes; qualifique "
        + "incertezas e não apresente ficção ou metáfora como fato. Cada trecho deve acrescentar algo "
        + "e sugerir uma situação que possa ser mostrada. Respeite o estilo e as instruções do canal."
        + " Revise ortografia, acentuação, gramática, concordância e pontuação no idioma solicitado; "
        + "faça uma revisão final em voz alta e prefira formas naturais e inequívocas para a narração.")
}

fn split_regex() -> &'static FancyRegex {
    static RE: OnceLock<FancyRegex> = OnceLock::new();
    RE.get_or_init(|| FancyRegex::new(r"(?<=[.!?])\s+|\n+").expect("valid regex"))
}

fn word_regex() -> &'static regex::Regex {
    static RE: OnceLock<regex::Regex> = OnceLock::new();
    RE.get_or_init(|| regex::Regex::new(r"\W+").expect("valid regex"))
}

/// `re.split(pattern, text)` with no capture groups in `pattern`.
fn split_on(re: &FancyRegex, text: &str) -> Vec<String> {
    let mut parts = Vec::new();
    let mut last = 0;
    for found in re.find_iter(text) {
        let found = found.expect("fancy-regex match");
        parts.push(text[last..found.start()].to_string());
        last = found.end();
    }
    parts.push(text[last..].to_string());
    parts
}

/// Python's `round(x, 1)`: round-half-to-even on the binary value, not round-half-away-from-zero.
fn python_round1(x: f64) -> f64 {
    let scaled = x * 10.0;
    let floor = scaled.floor();
    let diff = scaled - floor;
    let rounded = if diff > 0.5 || (diff == 0.5 && (floor as i64) % 2 != 0) {
        floor + 1.0
    } else {
        floor
    };
    rounded / 10.0
}

/// Port of `narration_diagnostics` (`editorial_quality.py:31`).
pub fn narration_diagnostics(script: String) -> Result<serde_json::Value, String> {
    let raw_parts = split_on(split_regex(), &script);
    let sentences: Vec<String> = raw_parts
        .into_iter()
        .map(|part| part.trim().to_string())
        .filter(|part| !part.is_empty())
        .collect();

    let counts: Vec<usize> = sentences
        .iter()
        .map(|sentence| sentence.split_whitespace().count())
        .collect();

    let normalized: Vec<String> = sentences
        .iter()
        .map(|sentence| {
            let folded = sentence.to_lowercase();
            word_regex().replace_all(&folded, " ").trim().to_string()
        })
        .collect();

    let mut seen: IndexMap<&str, usize> = IndexMap::new();
    for value in &normalized {
        *seen.entry(value.as_str()).or_insert(0) += 1;
    }
    let duplicates: Vec<&str> = seen
        .iter()
        .filter(|(sentence, count)| **count > 1 && sentence.split_whitespace().count() >= 5)
        .map(|(sentence, _)| *sentence)
        .take(5)
        .collect();

    let long_sentences = counts.iter().filter(|&&count| count > 32).count();
    let total: usize = counts.iter().sum();
    let average = python_round1(total as f64 / (counts.len().max(1)) as f64);

    Ok(json!({
        "words": script.split_whitespace().count(),
        "sentences": sentences.len(),
        "long_sentences": long_sentences,
        "repeated_sentences": duplicates,
        "average_sentence_words": average,
    }))
}

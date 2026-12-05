//! Native Rust port of `server.js`: a zero-dependency static file server for the
//! Moneyprint/Lattice Cockpit frontend, plus its `/api/*` proxy to the gateway.
//!
//! `server.js` is a top-level script with no exported functions, so `rust-anything bridge`
//! refuses it ("exports no functions") — there is nothing function-shaped to record, diff or
//! gate against. It is ported by hand instead, and checked the same way everything else in this
//! whole-app port is: `rust-anything app replay` against the cases recorded from the real
//! server in `rust/app-cases/http/`. See `rust/RULES.md`.
//!
//! The `GATEWAY_PORT`/`PORT`-auto-increment startup behavior of `server.js` is not ported: this
//! binary already binds its one port the way every rust-anything front door does, in `main.rs`.

use axum::body::Bytes;
use axum::extract::Request;
use axum::http::{StatusCode, header};
use axum::response::{IntoResponse, Response};
use percent_encoding::percent_decode_str;

use crate::original::{self, ROOT};

fn mime_type(ext: &str) -> &'static str {
    match ext.to_ascii_lowercase().as_str() {
        "html" => "text/html; charset=utf-8",
        "css" => "text/css; charset=utf-8",
        "js" | "mjs" => "text/javascript; charset=utf-8",
        "json" => "application/json; charset=utf-8",
        "png" => "image/png",
        "jpg" | "jpeg" => "image/jpeg",
        "gif" => "image/gif",
        "svg" => "image/svg+xml",
        "ico" => "image/x-icon",
        "webp" => "image/webp",
        "mp4" => "video/mp4",
        "woff" => "font/woff",
        "woff2" => "font/woff2",
        "ttf" => "font/ttf",
        _ => "application/octet-stream",
    }
}

/// `path.normalize(reqPath).replace(/^(\.\.[\/\\])+/, '')`, then joined onto `ROOT` the way
/// `path.join` does: concatenating segments, never letting an absolute piece replace the base
/// (unlike `Path::join`, which would discard `ROOT` outright for an absolute `safePath`).
///
/// Node's `path.normalize` on an absolute path never keeps a leading `..` — one with nothing
/// left to pop is dropped, not preserved — so the explicit regex in `server.js` never actually
/// matches anything normalize didn't already remove; it is kept here only because the original
/// has it.
fn safe_file_path(req_path: &str) -> std::path::PathBuf {
    let mut kept: Vec<&str> = Vec::new();
    for segment in req_path.split(['/', '\\']) {
        match segment {
            "" | "." => {}
            ".." => {
                if kept.last().is_some_and(|s| *s != "..") {
                    kept.pop();
                }
            }
            segment => kept.push(segment),
        }
    }
    let mut path = std::path::PathBuf::from(ROOT);
    path.extend(kept);
    path
}

fn not_found(req_path: &str) -> Response {
    (
        StatusCode::NOT_FOUND,
        [(header::CONTENT_TYPE, "text/html; charset=utf-8")],
        format!("<h1>404 Não Encontrado</h1><p>Arquivo não encontrado: {req_path}</p>"),
    )
        .into_response()
}

/// Everything `server.js` does for a path outside `/api/*`.
async fn serve_static(req_path: &str) -> Response {
    let mut file_path = safe_file_path(req_path);
    let Ok(meta) = tokio::fs::metadata(&file_path).await else {
        return not_found(req_path);
    };
    if meta.is_dir() {
        file_path.push("index.html");
    }
    let ext = file_path.extension().and_then(|e| e.to_str()).unwrap_or("");
    let content_type = mime_type(ext);
    // A directory with no index.html, or a file removed between stat and read, is a 404 here
    // too, not a 500 — matches `server.js` treating ENOENT on the read specially.
    let Ok(content) = tokio::fs::read(&file_path).await else {
        return not_found(req_path);
    };
    (
        StatusCode::OK,
        [
            (header::CONTENT_TYPE, content_type),
            (header::CACHE_CONTROL, "no-cache"),
        ],
        content,
    )
        .into_response()
}

fn gateway_authority() -> String {
    let port = std::env::var("GATEWAY_PORT")
        .ok()
        .and_then(|p| p.parse::<u16>().ok())
        .unwrap_or(3000);
    format!("127.0.0.1:{port}")
}

/// `server.js`'s `/api/*` proxy: forwards the request as-is to the gateway and streams its
/// answer back; a 502 with the original's own Portuguese error body when the gateway refuses.
async fn proxy_api(authority: &str, parts: axum::http::request::Parts, body: Bytes) -> Response {
    match original::forward_raw(authority, parts.method, parts.uri, &parts.headers, body).await {
        Ok(answer) => original::into_response(answer).1,
        Err(_) => (
            StatusCode::BAD_GATEWAY,
            [(header::CONTENT_TYPE, "application/json; charset=utf-8")],
            format!(
                "{{\"error\": \"Gateway indisponível em {authority}. Rode \\\"docker compose up -d --wait\\\" ou \\\".\\\\iniciar-nativo.ps1\\\".\"}}"
            ),
        )
            .into_response(),
    }
}

pub async fn handle(req: Request) -> Response {
    let (parts, body) = req.into_parts();
    let raw_path = parts.uri.path();
    let req_path = match percent_decode_str(raw_path).decode_utf8() {
        Ok(decoded) if decoded == "/" || decoded.is_empty() => "/index.html".to_string(),
        Ok(decoded) => decoded.into_owned(),
        // `decodeURIComponent` throws `URIError` on an invalid escape, which crashes the
        // original's request handler (no catch around it). Returning 400 instead of replaying
        // that crash is an accepted difference: see rust/DECISIONS.md.
        Err(_) => return StatusCode::BAD_REQUEST.into_response(),
    };

    if req_path.starts_with("/api/") {
        let Ok(body) = axum::body::to_bytes(body, 64 * 1024 * 1024).await else {
            return (
                StatusCode::PAYLOAD_TOO_LARGE,
                "front door: request body too large or unreadable",
            )
                .into_response();
        };
        return proxy_api(&gateway_authority(), parts, body).await;
    }

    serve_static(&req_path).await
}

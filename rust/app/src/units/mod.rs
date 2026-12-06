//! Hand-wired, not by `rust-anything app wire`: the `server` unit (`server.js`) exports no
//! functions, so it cannot be bridged, recorded or gated as a unit crate — `app wire` requires
//! one. It is checked instead by `rust-anything app replay` against `rust/app-cases/http/`. See
//! `units/server.rs` and `rust/RULES.md`.
//!
//! Kill switch, matching the convention `app wire` uses for bridged units:
//! `RUST_ANYTHING_UNIT_SERVER=original` sends every request back to the original Node process.

mod server;

use axum::Router;
use axum::extract::{Request, State};
use axum::response::Response;

use crate::original::{self, Original};

async fn route(state: State<Original>, req: Request) -> Response {
    if std::env::var("RUST_ANYTHING_UNIT_SERVER").as_deref() == Ok("original") {
        return original::proxy(state, req).await;
    }
    server::handle(req).await
}

pub fn router() -> Router<Original> {
    Router::new().fallback(route)
}

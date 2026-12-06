# Map

## Goal

Port the Moneyprint/Lattice Cockpit repo's three deployable pieces to Rust,
one app at a time, keeping the app runnable at every step via a Rust front
door that falls back to the original until each unit is ported. `lattice-app/`
(the JSX UI) stays JavaScript in all three — it's a `keep` unit.

## ADR index

See `rust/DECISIONS.md`.

- ADR-001: scope is three sequential whole-app ports (Node server → turbo-accelerator → gateway)
- ADR-002: equivalence bar is "equal after normalizing"
- ADR-003: turbo-accelerator keeps moviepy/app calls in Python
- ADR-004: gateway's HTTP layer reimplements only recorded routes in axum
- ADR-005: turbo-accelerator stays entirely in Python, nothing ported

## App 1: Node static server (`server.js` + `shared/`)

State: **in progress** — claimed by this session, 2026-12-04.
Shape: server. Entry points: `server.js` (http server), `scripts/version.js` (cli).
`lattice-app/` (3174 lines) stays `keep` behind the front door.

Checkpoint reached 2026-12-04: `rust/app` front door scaffolded and built
(axum + a raw-hyper proxy for the fallback — `reqwest`/`url` would otherwise
normalize `..` path segments before they reached the original, which broke
path-traversal cases; fixed in `rust/app/src/original.rs::proxy`).
`app replay` 208/208, fallback rate 100% (no unit wired yet), `cargo fmt` +
`cargo clippy -D warnings` clean. Toolchain note: this machine had no Rust
toolchain; installed `rustup` (stable-x86_64-pc-windows-msvc) and VS Build
Tools' C++ workload (needed for the MSVC linker) to proceed.

| Unit | State | Notes |
| --- | --- | --- |
| `server.js` | **done** | ported by hand into `rust/app/src/units/server.rs` (no exported functions to bridge — see RULES.md). `app replay` 208/208, fallback rate 0% |
| `scripts/version.js` | open | wave 0, 47 lines, readiness 87, bridge napi-rs. Separate dev CLI (`npm run version:check`/`bump`), not part of the running server; low priority |
| `shared/` | keep | client-side JS, loaded by the browser, never executed by this server process. Served as static bytes by the already-ported `serve_static` — not a function-level port target, same as `lattice-app/` |
| `lattice-app/` | keep | UI, stays JS |

No dependencies to research (none found by `analyze`).

Checkpoint reached 2026-12-04 (continued): `server.js` ported. `app replay`
208/208, fallback rate 0% — the Rust binary no longer needs the Node process
for any case in the recorded suite. `cargo fmt`/`clippy -D warnings` clean.
Kill switch (`RUST_ANYTHING_UNIT_SERVER=original`) verified working by hand
(bridge/wire tooling doesn't apply here since there's no bridged crate).
Remaining for App 1: `scripts/version.js` (low priority, standalone dev CLI),
then `app lift` once that's done or dropped from scope.

## App 2: turbo-accelerator

State: **done** (nothing ported) — 2026-12-05. See ADR-005.
Shape: library (no main/server — public API is the front door).

| Unit | State | Notes |
| --- | --- | --- |
| `moneyprinter_accelerator.py` | keep | `bridge` refused: its only export, `install()`, returns nothing (pure side effect — monkey-patches `app.services.material`/`video` and `moviepy.VideoClip`). The 6 candidate pure helpers are private, non-exported, cold-path — not hand-ported per ADR-005 |
| `sitecustomize.py` | keep | interpreter-startup glue (`sys.path` + `install()` call), not a function-level port target |

Dependencies: `app`, `moviepy` — moot, nothing ported (ADR-005).

## App 3: gateway

State: **in progress** — claimed 2026-12-05.
Shape: server. Entry points: `main.py` (FastAPI server), plus CLI workers
(`generation_worker.py`, `operator_worker.py`, `growth/outbox_worker.py`,
`growth/worker.py`).

Rust crates live under `gateway/rust/` (`app_front_door` writes `gateway/rust/app`
and `gateway/rust/app-cases` unconditionally when `repo` is the `gateway/`
directory, which it must be here since the run command and every relative
path in `main.py` are relative to that package) — unlike App 1, where
`rust/app` sits at the repo root because `server.js` does too.

| Unit | State | Notes |
| --- | --- | --- |
| `editorial_quality.py` | **done, enabled** | `gateway/rust/editorial-quality-rs` (pyo3, scaffold end-state). `diff` 422/422 exact, `gate` pass (fmt/clippy/held-out all green). `bench`: 0.11x on `writing_brief` (FFI overhead dominates a trivial function), 2.3x on `narration_diagnostics` (regex-heavy) — not shipped standalone; stays scaffold until the HTTP front door calls it natively (no pyo3 hop) |
| `services/scripts.py` | **done, enabled** | `gateway/rust/services-scripts-rs` (pyo3, scaffold end-state). 11 of 15 exports ported (`generate_long_script`, `reference_structure`, `visual_terms` kept — AI/subprocess calls, ADR-003's pattern; `normalize_proposal` kept — arbitrary-dict stringification, a task of its own); `long_script_events` is a generator, kept automatically. `diff` 2497/2497 (2 known-diffs: `int-beyond-i64` on `short_script_max_words`/`min_words`), `gate` pass incl. held-out. Found and fixed a real circular-import fragility in the original (`gateway/services/__init__.py` now imports `gateway.main` first, see RULES.md) and a genuine None-vs-typed-default gap (`script_duration_budget`'s `voice_rate` is `Option<f64>` in the port, not `f64`, so an explicit `None` the original tolerates until it's used doesn't fail at the PyO3 boundary — see RULES.md) |
| `services/turbo.py` | **done, enabled** | `gateway/rust/turbo-rs` (pyo3, scaffold end-state, bridged with `--force`: `analyze` now lumps all of `services/` into one blocked unit over fastapi, but this file's 5 pure exports don't touch it). 5 of 9 exports ported (`turbo_headers`, `is_retryable`, `unwrap`, `map_turbo_state`, `turbo_relative_path`); `api_key`, `send_with_retry`, `turbo_request`, `download_turbo_file` kept — `**kwargs`, reads the environment, or returns nothing. `diff` 650/650 exact, `gate` pass incl. held-out, no known-diffs. `turbo_headers` duplicates the kept `api_key`'s env/key-file read (see RULES.md) instead of leaving its only caller unported. `is_retryable`'s `exc` argument arrives as the generic `$object` marker (class name only, no module/MRO); matched by hand against httpx's real exception hierarchy — see RULES.md |
| `services/channels.py` | **done, enabled** | `gateway/rust/channels-rs` (pyo3, scaffold end-state, bridged with `--force` + an explicit 18-entry `keep` list after tracing transitive impurity by hand). 8 of 26 exports ported (`clean_language`, `default_voice_for_language`, `video_profile_from_settings`, `normalize_channel_profile`, `normalize_visual_guides`, `tiktok_account`, `youtube_description`, `map_upload_post_status`); the other 18 kept — direct SQLite reads/writes, Google/TikTok API calls, OAuth file I/O, or `**kwargs` (including everything that transitively calls `default_channel_video_defaults`, which reads the `settings` table). `diff` 1450/1450 exact, `gate` pass incl. held-out, no known-diffs. `bench` verdict unchanged ("do not ship for speed") — enabled anyway for the same accepted trade-off. Found and fixed two key-ordering bugs: `video_profile_from_settings`'s dict-literal spread order, and a genuinely nondeterministic one — `normalize_channel_profile`'s color-field loop iterates a Python `set` (`CHANNEL_PROFILE_COLORS`) whose order depends on the interpreter's hash seed, not insertion order; matched the recording's order by trial (see RULES.md for both). Enabled in place, kill switch `RUST_ANYTHING_UNIT_CHANNELS=original`, swap and fallback verified by hand. Re-ran `app replay` — still 332/332 |
| `__init__.py` | open | wave 0, 4 lines, ready — but it is bare glue (one import, no exported functions): nothing to port |
| `operator_worker.py` | open | wave 0, 11 lines, caution |
| `generation_worker.py` | open | wave 0, 32 lines, caution |
| `growth/` | open | wave 0, 549 lines, blocked on fastapi (ADR-004: reimplement recorded routes) |
| `main.py` | open | wave 0, 614 lines, blocked on fastapi |
| `visual_specialists.py` | open | wave 0, 565 lines, blocked on fastapi |
| `auto_generation.py` | open | wave 0, 1236 lines, blocked on fastapi |
| `routers/` | open | wave 0, 1773 lines, blocked on fastapi |
| `services/` (remaining files) | open | wave 0, blocked on fastapi |

Checkpoint reached 2026-12-05: `editorial_quality.py` (the `start_here` unit)
ported and gated. Front door built (`gateway/rust/app`, axum) against 332
recorded HTTP cases (32 hand-written read-only inputs covering every GET
route across `main.py` and every router, plus 300 generated traps) —
`app replay` 332/332, fallback rate 100% (no unit wired yet). Found and fixed
a real proxy bug along the way: the fallback's shared `reqwest::Client`
connection pool got corrupted by the `/api/jobs/{id}/events` SSE route,
breaking the next request reused on that connection (`error sending request`,
not a wrong response) — fixed with `pool_max_idle_per_host(0)` in
`original.rs::Original::start`, see RULES.md. `cargo fmt`/`clippy -D warnings`
clean.

Recorded coverage is read-only GETs only (health/version/status, projects,
jobs, settings, channels, agents, assistant, runtime) — no POST/PUT/PATCH/
DELETE bodies, and the `growth/` and `auto_generation` routers aren't
recorded yet (need more setup: Postgres/minio for growth, AI provider calls
for auto_generation).

Checkpoint reached 2026-12-05 (continued): `editorial_quality.py` has no
ported HTTP caller yet (only reached from `services/scripts.py` and
`visual_specialists.py`, both still fully on the fallback), so native
front-door wiring (`app wire`) doesn't apply to it. Enabled it in place
instead (`rust-anything enable`): `editorial_quality.py`'s two functions now
delegate to the compiled Rust extension for every Python caller, kill switch
`RUST_ANYTHING_UNIT_EDITORIAL_QUALITY=original`. Verified the swap (confirmed
`writing_brief.__module__ == "editorial_quality_rs._native"`, confirmed the
kill switch falls back) and re-ran `app replay` — still 332/332. Accepted
trade-off: `bench` found this is a net ~2x slowdown for `writing_brief` alone
(FFI overhead on a trivial function) offset by `narration_diagnostics` being
2.3x faster — a correctness-equivalence step, not a speed win; the real win
comes once a caller (e.g. `services/scripts.py`'s prompt builders) is itself
ported and calls this logic as native Rust with no FFI hop.

Checkpoint reached 2026-12-05 (continued again): ported `services/scripts.py`,
the first real caller of `editorial_quality.writing_brief` (`short_script_prompt`
inlines a duplicate of `writing_brief("short")` rather than cross-crate-linking
it — see RULES.md). `gate` pass (2497/2497 incl. 2 documented known-diffs),
`bench` verdict is "do not ship for speed" (FFI overhead on these small
functions individually) same as `editorial_quality.py` — enabled anyway for
correctness-equivalence, same trade-off already accepted there. Enabled in
place (`rust-anything enable`), kill switch `RUST_ANYTHING_UNIT_SCRIPTS=original`,
swap and fallback verified by hand. Re-ran `app replay` — still 332/332.

Checkpoint reached 2026-12-05 (continued again, 2): looked for a further
native caller of `scripts.py`/`editorial_quality` to port (the "Next" line
below, as it stood) and found there isn't one: the only real callers are
`routers/scripts.py`'s route handlers and `visual_specialists.py`/
`auto_generation.py`'s functions, and every one of them is itself an async
wrapper around an AI provider or `turbo_request` (kept, ADR-003's pattern) —
confirmed by reading each call site, not by the stale wave/size heuristics
that suggested them. Ported an independent unit instead: `services/turbo.py`
(`gateway/rust/turbo-rs`), the HTTP client's pure parts — `is_retryable`,
`unwrap`, `map_turbo_state`, `turbo_relative_path`, and `turbo_headers`
(which duplicates the kept `api_key`'s env/key-file read rather than leaving
its only caller unported, see RULES.md). Bridged with `--force`: `analyze`
now lumps all of `services/` into one `blocked` unit over `fastapi`, but
none of these 5 exports touch it. `gate` pass (650/650, held-out clean, no
known-diffs needed), `bench` verdict unchanged from the other two scaffold
units ("do not ship for speed") — enabled anyway for the same accepted
correctness-equivalence trade-off. Enabled in place, kill switch
`RUST_ANYTHING_UNIT_TURBO=original`, swap and fallback verified by hand.
Re-ran `app replay` — still 332/332.

Checkpoint reached 2026-12-05 (continued again, 3): bridged and ported
`services/channels.py` next, on the user's "Bridge another unit" go-ahead.
Naive `--force` with no `keep` list exported 26 functions, most actually
impure (DB/Google-API/file I/O reached only transitively through other,
correctly-kept functions) — fixed by reading the whole file, classifying
every export by hand, and re-bridging with an explicit 18-entry `keep` list.
8 pure exports ported: `clean_language`, `default_voice_for_language`,
`video_profile_from_settings`, `normalize_channel_profile`,
`normalize_visual_guides`, `tiktok_account`, `youtube_description`,
`map_upload_post_status`. `diff` 1450/1450 exact, `gate` pass incl.
held-out, no known-diffs. Hit and fixed two key-order bugs along the way
(a dict-literal-spread order and a genuinely nondeterministic Python `set`
iteration order), both now documented in RULES.md. `bench` verdict
unchanged ("do not ship for speed") — enabled anyway for the same accepted
trade-off, kill switch `RUST_ANYTHING_UNIT_CHANNELS=original`. Re-ran
`app replay` — still 332/332.

Next: no further native caller of an already-ported unit is available
without crossing into kept AI/FastAPI-bound code (ADR-003/004's boundary).
Either bridge another independent pure unit from `services/` (`--force` +
a hand-classified `keep` list, same pattern as `turbo.py` and
`channels.py` — `services/util.py`, `services/jobs.py`, `services/settings.py`,
`services/agents.py`, etc. per `analyze`'s bridgeable counts), or grow HTTP
coverage toward the mutating routes with real request bodies, or start
researching `growth/`'s and `auto_generation.py`'s blockers.

Dependencies to research (background subagents, before porting units that use them):
`gateway` (internal, unknown fit — likely just package-relative imports, check),
`googleapiclient`, `google`, `google-auth-oauthlib`, `google-api-python-client`,
`minio`, `temporalio`, `pydantic` (partial: serde+garde), `psycopg` (partial: sqlx),
`httpx` (good: reqwest), `redis` (good: redis crate).

## Open questions

- None blocking App 1. App 2/3 dependency research starts once App 1 reaches
  its checkpoint.

## Out of scope

- `lattice-app/` (JSX UI) and `shared/` (client-side JS the browser executes) — both stay
  JavaScript; the Rust server just serves their files as static bytes.
- Replacing `moviepy` with a Rust video crate (ADR-003).
- Full FastAPI feature parity in axum — only recorded routes (ADR-004).

## Checkpoints

Stop for the user's go-ahead after each app's front door passes `app replay`
at 100%, and again after each app's units are fully ported (before moving to
the next app).

# Decisions

## ADR-001: Scope is three separate whole-app ports, run in sequence
Status: accepted (2026-12-04)
Context: The repo holds three independently deployable pieces: a Node.js static
dashboard server (`server.js` + `shared/`), a Python FastAPI backend (`gateway/`),
and a Python performance overlay (`turbo-accelerator/`). `lattice-app/` (JSX UI)
stays in JavaScript regardless, as a `keep` unit behind whichever front door
serves it.
Decision: Treat each of the three as its own whole-app port, each with its own
`rust/<app>/` subtree (front door, unit crates, cases), ported in this order:
1. Node static server (`server.js` + `shared/`) — smallest, no blocking
   dependencies, proves the front-door pattern.
2. `turbo-accelerator` — small Python overlay, one real blocker (`moviepy`).
3. `gateway` — the real FastAPI backend; largest, most dependencies to
   research, most blocked units.
Consequences: Each app gets its own MAP.md section and app-cases directory.
A unit never moves between apps. The shared root `rust/DECISIONS.md`,
`rust/GLOSSARY.md` and `rust/RULES.md` apply across all three so terms and
corrections carry over.

## ADR-002: Equivalence bar — equal after normalizing
Status: accepted (2026-12-04)
Context: None of the three apps is numeric-heavy; JSON/HTTP responses and log
lines matter more than exact byte formatting.
Decision: Hold every port to "equal after normalizing": key order where it
doesn't reach a documented contract, float formatting, whitespace and error
text may differ in form but not in meaning. Timestamps/ids/other non-deterministic
values become `[..]` wildcards per `app record`'s noise detection.
Consequences: `diff`/`gate`/`app replay` run without `--float-tolerance` unless
a specific numeric unit needs one (decided per-unit if it comes up). Order that
really is part of a contract (e.g. a stable sort callers rely on) gets called
out explicitly in that unit's ADR, not silently normalized away.

## ADR-003: turbo-accelerator keeps moviepy/app calls in Python
Status: accepted (2026-12-04)
Context: `turbo-accelerator/moneyprinter_accelerator.py` wraps `moviepy` (video
editing) and an external `app` module. Neither has a Rust crate, and writing a
Rust video-editing layer is out of scope for this port.
Decision: Port the pure, callable logic (batch sizing math, provider ordering,
hashing/env parsing) to Rust. Every call into `moviepy` or `app` stays a `keep`
unit in Python; the Rust port calls back into it via PyO3 where it needs to,
or the original keeps calling that code directly and only calls into Rust for
the ported pure functions.
Consequences: `turbo-accelerator`'s fallback rate will not reach zero in the
"replace" sense for those two dependencies — its lift target is "every
non-moviepy/app piece is Rust", not a fully fallback-free binary. This is
accepted scope, not a blocker to resolve later.

## ADR-004: gateway's HTTP layer — reimplement only recorded routes in axum
Status: accepted (2026-12-04)
Context: `fastapi`/`uvicorn` have no Rust equivalent; `main.py`, `routers/`,
`services/`, `auto_generation.py`, `growth/` and `visual_specialists.py` are
all blocked on `fastapi` by `analyze`.
Decision: The axum front door answers exactly the HTTP routes/behavior that
recorded cases (`app record --http`) exercise. Routes with no recorded case
keep proxying to the original FastAPI process, which `app front-door` starts
on its own port. This is not a general FastAPI clone: no attempt to reproduce
dependency-injection, OpenAPI generation, or middleware the recorded cases
don't exercise.
Consequences: The fallback rate for `gateway` depends directly on how many
routes/behaviors get recorded; growing coverage (via `obligations --evidence`)
is how the fallback rate goes down, not by guessing at unrecorded behavior.

## ADR-005: turbo-accelerator stays entirely in Python (nothing ported)
Status: accepted (2026-12-05)
Context: `analyze` found `moneyprinter_accelerator.py` has exactly one export,
`install()`, which returns nothing (pure side effect: monkey-patches
`app.services.material`/`video` and `moviepy.VideoClip`) — `bridge` refuses it
outright, the same reason it refused `server.js`. Unlike `server.js`, there is
no whole-app HTTP harness here to fall back on for verification. The only
candidate pure logic (`_int_env`, `_download_batch_size`, `_provider_order`,
`_safe_filename`, `_public_url`, `_is_dns_error`) is private, non-exported,
and cold-path: called a handful of times per video job, not in a hot loop.
Decision: Do not hand-port these helpers. Building a new PyO3/maturin
extension crate for 6 tiny cold-path functions, hand-verified with no
diff/gate coverage, adds a cross-language FFI boundary for no measurable
speedup. `turbo-accelerator` is `keep`: it stays Python, untouched, for the
whole app. This supersedes ADR-003's "port the pure logic" consequence now
that bridge's own analysis confirms there is no exported surface to port it
through.
Consequences: App 2 contributes no Rust code. Move directly to App 3
(`gateway`) per the approved port order (Node → turbo-accelerator → gateway).

# Rules

Behavior the user has corrected or accepted so far. Read before porting the next unit.

## server.js (App 1, Node static server)

- `server.js` exports no functions (top-level script): `rust-anything bridge` refuses it
  ("exports no functions"). It was ported by hand into `rust/app/src/units/server.rs` and
  wired by hand in `rust/app/src/units/mod.rs` (not `rust-anything app wire`, which requires a
  bridged unit crate). Checked with `rust-anything app replay` against the whole-app cases in
  `rust/app-cases/http/` instead of `diff`/`gate` on a unit crate. Kept the
  `RUST_ANYTHING_UNIT_SERVER=original` kill-switch convention by hand to match bridged units.
- The fallback proxy (`rust/app/src/original.rs::forward_raw`) must never go through `reqwest`
  for forwarding an already-received request: `reqwest` builds its request from a `url::Url`,
  which normalizes `.`/`..` path segments (even percent-encoded ones, per the WHATWG URL spec)
  before the request reaches its destination. That silently changed path-traversal probes
  (`/shared/../../etc/passwd`, `/%2e%2e/etc/passwd`) which the original is expected to see
  literally. Fixed by connecting with a raw `hyper::client::conn::http1` connection and reusing
  the incoming `http::Uri` verbatim as the outgoing request-target, which is not reparsed by the
  `url` crate's normalizer. Any future app that proxies a request it received (not one it
  constructs itself) must do the same.
- Accepted differences from the original (equivalence bar: ADR-002, "equal after normalizing"),
  none exercised by a recorded case, so none needs a `known-diffs.jsonl` entry yet:
  - `decodeURIComponent` throws `URIError` on a malformed percent-escape, crashing the original's
    request handler (no catch around it). The port returns `400 Bad Request` instead of
    replicating the crash.
  - A file-system error other than "not found" while reading a file (e.g. a permission error)
    produces Node's own `err.message` text in the original's 500 body; the port's text would be
    Rust's `io::Error` message instead, which differs in wording. Only the status code (500) is
    guaranteed to match.
  - `server.js`'s auto-retry on `EADDRINUSE` (bump the port and retry) is a startup behavior, not
    a per-request one, and is not ported: this binary binds the one port every rust-anything
    front door binds, in `main.rs`.

## editorial_quality.py (App 3, gateway)

- Python's `str.casefold()` is more aggressive than lowercasing (e.g. German `ß` -> `ss`); Rust's
  `str::to_lowercase()` is the nearest built-in and was used as the approximation. `diff` passed
  422/422 exact (no float tolerance, no known-diffs) so the generated/held-out cases never hit a
  casefold-vs-lowercase divergence, but a future unit that casefolds text with `ß`-like characters
  should re-check this rather than assume `to_lowercase()` is equivalent.
- Python's `round(x, n)` is round-half-to-even on the double's exact binary value, not
  round-half-away-from-zero like `f64::round()`. Implemented as `python_round1` in
  `rust/gateway/editorial-quality-rs/src/port.rs`: scale by 10, compare the fractional part to
  exactly 0.5, break ties to even. Reuse this (generalized to `n` digits) for any future port of
  Python `round()`, rather than `f64::round()` or naive `format!("{:.1}")`.
- `re.split()` with a lookbehind pattern (here `(?<=[.!?])\s+|\n+`) needs `fancy-regex`, which has
  no built-in `.split()`: implemented by hand via `find_iter` + slicing (push the text before each
  match, skip the match, repeat) — this exactly matches `re.split()`'s semantics for a pattern with
  no capture groups. A pattern with capture groups would need the captured groups interleaved too;
  not needed here.
- `collections.Counter(iterable).items()` iterates in first-insertion order (Python 3.7+ dict
  order), which reached the output here (`repeated_sentences`, sliced to `[:5]`). Replicated with
  `indexmap::IndexMap` as the counter, per the existing "ordered maps" rule in the skill guide.
- `main.py` lives inside the `gateway` package (`gateway/__init__.py` exists) and uses absolute
  imports (`from gateway.auto_generation import ...`), so running it needs the repo root (the
  parent of `gateway/`) on `sys.path`, not just the right working directory. Since `app_record`'s
  `repo` must be `gateway/` itself (see below), its `run` command can't just be
  `["python", "-m", "uvicorn", "gateway.main:app", ...]` — that fails to import `gateway`. Fixed
  with a tiny launcher, `gateway/rust/_serve.py`, that inserts the repo root onto `sys.path` before
  calling `uvicorn.run("gateway.main:app", ...)`; `run` is `["python", "rust/_serve.py", "{port}"]`.
  Any future app with this package-nesting shape needs the same kind of launcher.
- The generated fallback proxy's `reqwest::Client` (`gateway/rust/app/src/original.rs::Original`)
  pools and reuses connections to the original by default. `gateway`'s `/api/jobs/{id}/events` is a
  real SSE route (`StreamingResponse`, up to 3600 chunks); hitting it and then immediately reusing
  the pooled connection for the next request made that next request fail with "error sending
  request" — a true connection-level error, not a wrong response, because the server-side
  connection was left in a state the pool didn't track correctly. Fixed by disabling pooling
  entirely: `.pool_max_idle_per_host(0)` on the client builder, so every proxied request gets a
  fresh TCP connection. Apply this to every app's fallback proxy that might front a streaming
  route, not just where it was caught by a recorded case.
- Rust crates for `gateway` live at `gateway/rust/<unit>-rs/`, because `app_front_door` always
  writes `<repo>/rust/app` and `<repo>/rust/app-cases`, and `repo` must be the `gateway/` directory
  itself (the run command and every relative path in `main.py`, e.g. `DATA_DIR`, are relative to
  that package). App 1's `rust/app` sits at the repo root only because `server.js` does too — don't
  assume every app's Rust tree lands at the repo root; it lands wherever that app's own `repo` root
  is.
- A Python exception instance crossing the pyo3 boundary (e.g. an `exc: Exception | None` parameter) arrives as the generic `$object` marker (`{"$object": "<ClassName>", "attrs": {...}}`): class name only, no module or MRO. Match the class name by hand against the library's real exception hierarchy (confirmed via a `py -c` introspection of `dir(module)` and each class's `__bases__`) rather than trying to recover the module.
- A function that calls `.get()` or subscripts (`obj[key]`) its top-level dict argument without Python itself checking the type first must add an explicit type guard before doing the same in Rust: a non-dict raises `AttributeError: '<type>' object has no attribute 'get'` for `.get()`, and for subscripting, `KeyError` (dict missing key), `TypeError: list indices must be integers or slices, not str` (list), `TypeError: string indices must be integers, not 'str'` (string), or `TypeError: '<type>' object is not subscriptable` (everything else). Write a `require_dict`/`subscript_str_key` helper pair once per crate and call it at the top of every such function, including again on any nested value obtained via an `... or fallback` idiom before that nested value is itself `.get()`-ed or subscripted.
- A Python dict-literal with a spread (`{"a": x, **other}`) puts explicit keys first in their written order, then `other`'s own keys in `other`'s order. Replicate this exact insertion order in the Rust port (insert the explicit keys first, then loop `other` in its own order) whenever `diff`/`gate` compare key order (`ignore_key_order` is false by default).
- A Python `set` literal used as a fixed collection to loop over (not a dict) has NO defined iteration order: it depends on the interpreter's string-hash seed, confirmed experimentally (`py -c "print(list({'a','b'}))"` gives different orders run-to-run without `PYTHONHASHSEED` fixed, but a stable order under a fixed seed). The tell in `diff` is every mismatching case showing the exact same two-key swap in an otherwise-correct result. There is no principled fix — try one loop order, diff, and if every mismatch is that same swap, try the other order; whichever order the recording process's interpreter happened to use is the one the port must hardcode. Re-check if the crate is ever re-recorded under a different hash seed.
- When a function's only purpose is to delegate to another function that stays kept (e.g. for reading the environment), and nothing else in the kept function's body is impure, duplicate the kept function's logic inside the ported crate (re-implementing the same env/file read) rather than leaving the calling function unported — this lets the export cross the pyo3 boundary with no FFI hop back into Python for a value that never needs Python's own state.
- A function's return type must preserve the original's raw JSON shape when the Python code never calls `str()` (or another coercion) on that value before returning it, even if the function's type annotation claims a narrower type (e.g. `str`): use `serde_json::Value` for that return position instead of forcing `String`/`Option<String>`, or a later case whose underlying value is a non-string JSON type (int, bool, nested object) will mismatch.

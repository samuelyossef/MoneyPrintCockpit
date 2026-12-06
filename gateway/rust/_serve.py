"""Launcher for `rust-anything app record`/`app replay`: makes `gateway` importable as a
top-level package (its parent directory is not otherwise on sys.path when this repo's
`repo` root, for the Rust tooling, is `gateway/` itself) and starts uvicorn on the given port.
"""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

import uvicorn

if __name__ == "__main__":
    port = int(sys.argv[1])
    uvicorn.run("gateway.main:app", host="127.0.0.1", port=port, log_level="warning")

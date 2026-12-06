#!/usr/bin/env bash
# Fetch Forma at a pinned commit for local use only (GPL-3; never committed here) and build the native binary.
set -euo pipefail
FORMA_COMMIT=bbd102391bb58932fdbcc3a5865486ccb5245487
cd "$(dirname "$0")/.."
[ -d vendor-ref/forma ] || git clone https://github.com/wrong-nebula/forma vendor-ref/forma
git -C vendor-ref/forma fetch -q origin && git -C vendor-ref/forma checkout -q "$FORMA_COMMIT"
command -v cargo >/dev/null || { echo "cargo missing: install rustup (minimal profile)"; exit 1; }
(cd vendor-ref/forma && cargo build --release -p forma-cli)
ls -l vendor-ref/forma/target/release/forma

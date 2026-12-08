#!/usr/bin/env bash
set -euo pipefail
h=$(cd -- "$(dirname -- "$0")"; pwd)
cd "${V2104_EVIDENCE:-/home/ubuntu/tarot-v2104-evidence}"
export R6_EXECUTE=1
bash "$h/gate.sh"
exec node "$h/chrome-parity.cjs"

#!/usr/bin/env bash
set -euo pipefail
# Match existing browser lock order. Release any partial acquisition before retrying.
h=$(cd -- "$(dirname -- "$0")"; pwd)
e=/home/ubuntu/tarot-v2104-evidence
report=/home/ubuntu/tarot-report-v2104.md
while :; do
 if (
  exec 8>>/tmp/tarot-browser-evidence.lock
  flock -n -E 75 8 || exit "$?"
  exec 9>>/tmp/zoo-tarot-browser.lock
  flock -n -E 75 9 || exit "$?"
  exec 7>>/tmp/tarot-browser.lock
  flock -n -E 75 7 || exit "$?"
  bash "$h/gate.sh" || exit "$?"
  exec "$@"
 ); then
  exit 0
 else
  rc=$?
 fi
 ((rc == 75)) || exit "$rc"
 msg="[$(date -Is)] 候选保持运行；浏览器锁链或资源门暂不可用（rc=75），20 秒后重试。"
 printf '%s\n' "$msg" >> "$e/status.txt"
 printf '\n- %s\n' "$msg" >> "$report"
 sleep 20
done

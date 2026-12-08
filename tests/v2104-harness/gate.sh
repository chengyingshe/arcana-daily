#!/usr/bin/env bash
set -eu
mem=$(awk '/^MemAvailable:/ {print $2}' /proc/meminfo)
(( mem >= 716800 )) || exit 75
if ps -eo comm=,args= | awk '$1 ~ /^python/ && /simulate\.py --mode/ {busy=1} END {exit !busy}'; then exit 75; fi

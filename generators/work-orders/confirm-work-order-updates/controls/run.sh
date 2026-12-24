#!/bin/bash
# Run every control through the real task stack with Harbor's oracle agent, each as solution/solve.py in a copy
# of the task. usage: run.sh <harbor binary> <jobs dir> [control ...]
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd); task=$(cd "$here/../../../../tasks/work-orders/confirm-work-order-updates" && pwd)
harbor=$1; jobs=$2; shift 2
controls=${*:-$(cd "$here" && ls *.py | grep -v common.py | sed 's/\.py$//')}
for c in $controls; do
  tmp=$(mktemp -d)/confirm-work-order-updates; cp -r "$task" "$tmp"
  cp "$here/common.py" "$tmp/solution/"; cp "$here/$c.py" "$tmp/solution/solve.py"
  "$harbor" run -p "$tmp" -a oracle --jobs-dir "$jobs/$c" > "$jobs/$c.out" 2>&1 || true
  result=$(ls -d "$jobs/$c"/*/confirm-work-order-updates__*/ | tail -1)
  echo "$c reward=$(cat "$result/verifier/reward.txt" 2>/dev/null || echo none) $(head -c 160 "$result/verifier/test-stdout.txt" 2>/dev/null | tail -1)"
  rm -rf "$(dirname "$tmp")"
done

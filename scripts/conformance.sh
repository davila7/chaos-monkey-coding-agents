#!/usr/bin/env bash
# Runs SPEC 9.6 conformance for one harness version and writes its capability file.
#   scripts/conformance.sh <claude-code|pi|opencode|codex|fx|muse> <version> <model id> [--gap type:class=reason ...] [--not-applicable type:probe=reason ...]
# Needs Docker, uv, pnpm and ANTHROPIC_API_KEY (META_API_KEY for muse). Each cell runs 3 times.
# CONFORMANCE_HARBOR_ARGS is appended to every `harbor run`. The default triples
# the agent setup timeout: on slow hosts, parallel harness installs pass 360 s.
set -euo pipefail
harness=$1 version=$2 model=$3
shift 3
jobs=${CONFORMANCE_JOBS:-jobs/conformance/$harness@$version}
harbor_args=${CONFORMANCE_HARBOR_ARGS---agent-setup-timeout-multiplier 3}
root=$(cd "$(dirname "$0")/.." && pwd)
cd "$root"

case $harness in
  claude-code) build=packages/injector-claude-code/dist/tt; harbor_model=$model ;;
  pi) build=packages/injector-pi/dist/tt; harbor_model=anthropic/$model ;;
  opencode) build=packages/injector-opencode/dist/tt; harbor_model=anthropic/$model ;;
  # fx 0.0.21 runs packages/injector-fxh from ~/.fx/hooks.json and reaches Claude through AI Gateway (D-0065).
  fx) build=packages/injector-fxh/dist/tt; harbor_model=$model ;;
  # Codex reaches Claude through packages/responses-bridge, built below (D-0044).
  codex) build=packages/injector-codex/dist/tt; harbor_model=$model ;;
  # Muse Code calls Meta's API with its own model (D-0047).
  muse) build=packages/injector-muse/dist/tt; harbor_model=meta/$model ;;
  *) echo "unknown harness: $harness" >&2; exit 2 ;;
esac
if [ "$harness" = muse ]; then
  : "${META_API_KEY:?set META_API_KEY}"
elif [ "$harness" = fx ]; then
  : "${AI_GATEWAY_API_KEY:?set AI_GATEWAY_API_KEY}"
else
  : "${ANTHROPIC_API_KEY:?set ANTHROPIC_API_KEY}"
fi
# Harbor's Pi agent treats any ANTHROPIC_BASE_URL as a custom endpoint (V-10).
unset ANTHROPIC_BASE_URL
# fx goes to AI Gateway only; an Anthropic key would give it a second route.
if [ "$harness" = fx ]; then unset ANTHROPIC_API_KEY; fi

pnpm install --frozen-lockfile
# The site is not needed here, and `next build` stops on a Next.js advisory (unaddressed).
pnpm -r --filter '!@cmca/site' build
work=$jobs/plan
mkdir -p "$work"
uv run python -m cmca_harbor.conformance plan --harness "$harness" --version "$version" \
  --model "$harbor_model" --build "$build" --out "$work" --jobs "$jobs" > "$work.commands"
while IFS= read -r cmd; do
  echo "+ $cmd $harbor_args"
  eval "uv run $cmd $harbor_args" || echo "job failed: $cmd" >&2
done < "$work.commands"
uv run python -m cmca_harbor.conformance report --harness "$harness" --version "$version" --jobs "$jobs" "$@"

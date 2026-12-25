#!/usr/bin/env bash
# Runs every workload under every configuration in configs.tsv against the mock LLM server and stores
# the raw OTLP payloads in results/otlp/<config>/<workload>/ and what the mock returned in results/truth/.
# Needs the venvs from requirements/ (see README). External HTTPS is pointed at a dead proxy, so nothing leaves the machine.
set -euo pipefail
cd "$(dirname "$0")"; . ./env.sh
V=$TB_CACHE/venvs; OUT=results; MOCK=8099; CAP=4399
rm -rf $OUT/otlp $OUT/truth; mkdir -p $OUT/otlp $OUT/truth
$V/tools/bin/genai-mock-server --host 127.0.0.1 --port $MOCK > $OUT/mock.log 2>&1 & MPID=$!
$V/tools/bin/python capture.py $OUT/otlp $CAP & CPID=$!
trap 'kill $MPID $CPID 2>/dev/null' EXIT
sleep 2; curl -sf http://127.0.0.1:$MOCK/health >/dev/null
grep -v '^#' configs.tsv | while IFS=$'\t' read -r cfg fam targets envs; do
  wl=""; [[ $targets == *openai* ]] && wl="chat stream tools error"; [[ $targets == *agents* ]] && wl="$wl agent_tool handoff tool_error"
  for w in $wl; do
    mkdir -p $OUT/truth/$cfg
    env $( [[ $envs == - ]] || echo $envs ) \
      OTEL_EXPORTER_OTLP_ENDPOINT=http://127.0.0.1:$CAP/$cfg/$w OTEL_EXPORTER_OTLP_PROTOCOL=http/protobuf \
      OPENAI_BASE_URL=http://127.0.0.1:$MOCK/v1 OPENAI_API_KEY=sk-mock-key \
      HTTPS_PROXY=http://127.0.0.1:9 HTTP_PROXY=http://127.0.0.1:9 NO_PROXY=127.0.0.1,localhost \
      $V/$fam/bin/python workloads.py $fam $w $OUT/truth/$cfg/$w.json > $OUT/truth/$cfg/$w.log 2>&1 \
      && echo "ok   $cfg $w" || echo "FAIL $cfg $w"
  done
done

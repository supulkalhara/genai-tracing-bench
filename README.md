# Tracing benchmarks: what reaches the trace, and what the trace means

Two studies live here.

## 1. Silent text loss under attribute limits  -> [`unicode/`](unicode/)

**This is the study behind the current paper, "A Span That Looks Healthy: Silent Text Loss in
Eighteen Writing Systems Under OpenTelemetry Attribute Limits".** Start there.

8,188 public texts in eighteen writing systems go through the real OpenTelemetry Python SDK at
thirteen attribute length limits in three serialisation forms, are encoded by the exporter's own
OTLP protobuf encoder and parsed back from those bytes: 319,332 spans. It also tests eleven
mechanisms a team might reach for, and reports which of them restore the text, which cut on
grapheme boundaries, and which make the loss visible to a consumer.

Deterministic, CPU only, about a minute end to end, no model weights.
See [`unicode/README.md`](unicode/README.md) to rerun it.

## 2. GenAI convention conformance: what instrumentation emits, what backends read

The study behind an earlier paper, "One Convention, Eight Readings", which is not currently being
submitted. The measurements and the evidence table stand on their own and are kept here. It has
two halves.

**Emission (run).** Three instrumentation families trace the same seven scripted workloads against a local mock
LLM. The raw OTLP is captured and scored against the OpenTelemetry GenAI semantic conventions v0.1.0.

**Reception (not run).** Eight backends were studied from their documentation, their source code at a pinned commit,
their tests, changelogs and issues. No backend image was pulled and no backend was started. Every claim sits in
`backends/evidence.tsv` with the URL of the exact doc section, file lines at the commit, or issue that supports it.

### Rerun the emission half

Needs `uv`. The four virtual environments take about 200 MB and the two shallow registry checkouts 22 MB, all kept
outside the repository in `$TB_CACHE`.

```bash
. ./env.sh
for f in official openinference openllmetry tools; do
  uv venv -p 3.12 $TB_CACHE/venvs/$f && uv pip install -p $TB_CACHE/venvs/$f/bin/python -r requirements/$f.txt
done
git clone -q --depth 1 -b v0.1.0  https://github.com/open-telemetry/semantic-conventions-genai $TB_CACHE/registry/genai-v0.1.0
git clone -q --depth 1 -b v1.45.0 https://github.com/open-telemetry/semantic-conventions       $TB_CACHE/registry/semconv-v1.45.0
bash run_emit.sh                                  # 5 configurations x 7 workloads
$TB_CACHE/venvs/tools/bin/python score_emission.py  # writes results/emission.json
$TB_CACHE/venvs/tools/bin/python analyze.py         # writes the paper's tables to results/tables/
```

Cross-check with OpenTelemetry Weaver v0.28.0 (needs its release binary, 8 MB, from
https://github.com/open-telemetry/weaver/releases/tag/v0.28.0; set `WEAVER` to its path):

```bash
C=$TB_CACHE/registry/conformance-00c0e86; git init -q $C
git -C $C fetch -q --depth 1 https://github.com/open-telemetry/semantic-conventions-conformance 00c0e86daae738ccb8b67e4ab2fac13111ead42e
git -C $C checkout -q FETCH_HEAD
WEAVER=/path/to/weaver $TB_CACHE/venvs/tools/bin/python weaver_check.py
```

It replays every stored capture unchanged through `weaver registry live-check`, once with the conformance project's GenAI
policies as pinned and once with three one-line corrections (`PATCHES` in the script says what and why), and compares
violation counts with the scorer's: 31 of 35 agree with the pinned policies, 35 of 35 with the corrected ones.

`run_emit.sh` points external HTTPS at a dead proxy, so nothing leaves the machine. The mock LLM server is the one from the
OpenTelemetry conformance project at commit `00c0e86`, the commit GenAI v0.1.0 pins.

| File | What it is |
|---|---|
| `configs.tsv` | the five configurations: OpenLLMetry 0.64.1, OpenInference (default and GenAI mode), official 1.4b0 (default and content capture) |
| `workloads.py` | chat, stream, tools, error (OpenAI SDK 3.74.1) and agent_tool, handoff, tool_error (OpenAI Agents SDK 0.28.0) |
| `capture.py`, `otlp.py` | an OTLP/HTTP sink that stores each request as `.pb`, and its decoder |
| `score_emission.py` | the scorer: registry status of every key, span types, kinds, names, required attributes, content placement and JSON-schema validity, token totals against the mock, hand-off and error shape |
| `results/otlp/`, `results/truth/` | raw captures and what the mock returned |
| `results/emission.json` | the scores the paper reports |
| `weaver_check.py` | the Weaver cross-check |
| `results/weaver/`, `results/weaver.json`, `results/weaver-agreement.tsv` | raw Weaver reports (pinned policies), all findings for both policy sets, and Weaver's counts next to the scorer's |
| `analyze.py`, `results/tables/` | turns the scores and `backends/derived.tsv` into the LaTeX table rows `main.tex` reads |
| `results/findings/` | why the legacy `opentelemetry-instrumentation-openai-v2` 2.4b0 was left out (it fails to import) |
| `backends/evidence.tsv` | one row per backend claim: backend, field, finding, kind (doc, source, test, issue, changelog), source URL |
| `backends/derived.tsv` | what each backend would do with five captured span shapes, derived from `evidence.tsv`, not run |

### Selection (21 Dec 2026)

Libraries: every OpenAI instrumentation family above 1 M PyPI downloads a month (OpenLLMetry 4.40 M; OpenInference
3.13 M; official `openai-v2` plus `genai-openai`, 3.25 M). Targets: the OpenAI SDK (405.9 M) and the OpenAI Agents SDK
(18.6 M). Backends: self-hostable with native OTLP intake, top four by GitHub stars in each family. LLM-specific:
Langfuse v4.101.0, MLflow v3.19.0, Opik 2.5.7, Phoenix 23.2.0. General: SigNoz v0.156.0, SkyWalking 11.1.0,
Jaeger 2.23.0, OpenObserve v1.2.0. The commits are in `evidence.tsv`.

### Limits

The backends were not run, so the reception half reports what their code and docs say they do. A cell can be wrong
where a code path was missed. "No code reads X" rows rest on GitHub code search of the default branch, linked in the row.
The scorer is our own. Weaver confirms the seven checks both make, but in full only with the three policy corrections. Token
totals, content placement and hand-off shape have no Weaver counterpart.

## Licence

MIT, see `LICENSE`. Each study's corpus or captures carry the licences of their own sources, noted
in that study's section.

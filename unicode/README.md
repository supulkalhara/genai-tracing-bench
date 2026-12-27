# Silent text loss under OpenTelemetry attribute limits

The study behind "A Span That Looks Healthy". Everything here is deterministic, runs on a CPU in
about a minute, and downloads no model weights.

## What it does

8,188 public texts in eighteen writing systems are set on real spans through the OpenTelemetry
Python SDK at thirteen attribute length limits in three serialisation forms, encoded with the
exporter's own OTLP protobuf encoder, parsed back from those bytes, and compared with the input.
That is 319,332 spans. Nothing is simulated: the limit is applied by the SDK's own
`BoundedAttributes` and the bytes are the bytes an exporter would send.

## Rerun it

```bash
uv venv -p 3.12 .venv
uv pip install -p .venv/bin/python opentelemetry-sdk opentelemetry-exporter-otlp-proto-common \
                                   opentelemetry-proto regex
.venv/bin/python fetch_corpus.py      # ~1.3 MB of text from the HF datasets-server rows API
.venv/bin/python topup_corpus.py      # safe to rerun; fills in anything the first pass missed
.venv/bin/python sweep.py             # 319,332 spans -> results/sweep.jsonl   (~12 s)
.venv/bin/python mitigations.py       # eleven candidate fixes -> results/mitigations.json
.venv/bin/python analyze.py           # printed summaries -> results/tables/*.txt
.venv/bin/python tables.py            # the paper's LaTeX tables -> results/tables/*.tex
```

Pinned for the published run: CPython 3.12.12, opentelemetry-sdk 1.46.2, protobuf 7.37.1.

## Corpus

| Group | Source | Licence | What |
|---|---|---|---|
| parallel | Global-MMLU | Apache-2.0 | 400 exam questions per language in 18 languages, the same items throughout |
| native | Aya dataset | Apache-2.0 | 500 Sinhala questions written by volunteers, not translated |
| prose | Wikipedia (20231101) | CC BY-SA | opening text of 240 Sinhala and 248 Tamil articles, cut to 600 characters |

`fetch_corpus.py` reads rows over the datasets-server HTTP API, so no dataset is copied locally
beyond `results/corpus.jsonl`.

## Files

| File | What |
|---|---|
| `measure.py` | message shapes, the five cutting rules, grapheme segmentation, the marker record |
| `fetch_corpus.py`, `topup_corpus.py` | build `results/corpus.jsonl` |
| `sweep.py` | the SDK sweep; one row per (text, form, limit) in `results/sweep.jsonl` |
| `mitigations.py` | the eleven mechanisms of Table IV |
| `analyze.py` | readable summaries |
| `tables.py` | the LaTeX bodies the paper includes |

## The three serialisation forms

- **nested** structured attribute value, the form the GenAI conventions prefer
- **json_literal** compact JSON string, characters left alone
- **json_escaped** compact JSON string, every non-ASCII character as `\uXXXX`

The empty JSON wrapper is 56 characters in both JSON forms.

## Licence

MIT, see `../LICENSE`. The corpus file holds text from the three sources above under their own
licences; it is a working artefact of the measurement, not a redistribution of those datasets.

"""The same probe as sdks/go and sdks/node, so the three SDKs can be compared directly:
one plain string attribute, the SDK's own limit, read back after the SDK applied it.

    python probe.py [corpus.jsonl] > ../../results/sdk-python.jsonl
"""
import json, pathlib, sys
from opentelemetry.sdk.trace import TracerProvider, SpanLimits
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

LIMITS = [32, 48, 64, 96, 128, 192, 256, 384, 512, 768, 1024, 2048, 4096]
KEY = "gen_ai.input.messages"
HERE = pathlib.Path(__file__).parent
path = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "../../results/corpus.jsonl"
texts = [json.loads(l) for l in path.open(encoding="utf-8")]
print(f"{len(texts)} texts", file=sys.stderr)

units = lambda s: len(s.encode("utf-16-le")) // 2

for limit in LIMITS:
    exp = InMemorySpanExporter()
    tp = TracerProvider(span_limits=SpanLimits(max_attribute_length=limit))
    tp.add_span_processor(SimpleSpanProcessor(exp))
    tr = tp.get_tracer("unicode-study")
    for r in texts:
        with tr.start_as_current_span("chat") as s:
            s.set_attribute(KEY, r["text"])
    for r, sp in zip(texts, exp.get_finished_spans()):
        kept = sp.attributes.get(KEY, "")
        print(json.dumps(dict(sdk="python", id=r["id"], lang=r["lang"], script=r["script"],
                              src=r["src"], limit=limit,
                              src_cp=len(r["text"]), src_units=units(r["text"]),
                              src_bytes=len(r["text"].encode("utf-8")),
                              kept_cp=len(kept), kept_units=units(kept),
                              kept_bytes=len(kept.encode("utf-8")),
                              exact=(kept == r["text"]),
                              lone_surrogate=any(0xD800 <= ord(c) <= 0xDFFF for c in kept)),
                         ensure_ascii=False))
    tp.shutdown()
    print(f"limit {limit} done", file=sys.stderr)

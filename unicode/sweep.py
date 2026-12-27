"""Push every corpus text through the real OpenTelemetry Python SDK at a range of attribute
length limits, serialise with the real OTLP protobuf encoder, decode, and record what survived.

Nothing here is simulated: the limit is applied by the SDK's own BoundedAttributes, and the bytes
are produced by the exporter's own encoder.

    python sweep.py [--limits 32,64,...] [--max-texts N]

Writes results/sweep.jsonl, one row per (text, representation, limit).
"""
import argparse, json, pathlib, sys, time
sys.path.insert(0, str(pathlib.Path(__file__).parent))

from opentelemetry.sdk.trace import TracerProvider, SpanLimits
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.exporter.otlp.proto.common.trace_encoder import encode_spans
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest

import measure as M

HERE = pathlib.Path(__file__).parent
KEY = "gen_ai.input.messages"
DEFAULT_LIMITS = [32, 48, 64, 96, 128, 192, 256, 384, 512, 768, 1024, 2048, 4096]


def anyvalue(v):
    """OTLP AnyValue -> plain Python, so a decoded span can be compared with its source."""
    k = v.WhichOneof("value")
    if k is None:
        return None
    x = getattr(v, k)
    if k == "kvlist_value":
        return {kv.key: anyvalue(kv.value) for kv in x.values}
    if k == "array_value":
        return [anyvalue(e) for e in x.values]
    return x



def recover(kept, form):
    """What a consumer can actually read back: the user text, and whether the value still parses.

    A JSON string cut short does not parse, so a consumer must salvage the content field by hand;
    this mirrors that salvage so the comparison is about text retained, not about parser luck.
    """
    if kept is None:
        return "", False
    if form == "nested":
        try:
            return kept[0]["parts"][0]["content"], True
        except Exception:
            return "", False
    parses = True
    try:
        obj = json.loads(kept)
        return obj[0]["parts"][0]["content"], True
    except Exception:
        parses = False
    mark = '"content":"'
    i = kept.find(mark)
    if i < 0:
        return "", parses
    body = kept[i + len(mark):]
    if form == "json_escaped":
        # drop a trailing partial \uXXXX escape, then unescape what is whole
        while body and not _escapes_cleanly(body):
            body = body[:-1]
        try:
            return json.loads('"' + body + '"'), parses
        except Exception:
            return "", parses
    return body, parses


def _escapes_cleanly(s):
    try:
        json.loads('"' + s + '"')
        return True
    except Exception:
        return False


def emit(batch, limit):
    """Emit one span per item at this limit; return the decoded attribute and the dropped count."""
    exp = InMemorySpanExporter()
    tp = TracerProvider(span_limits=SpanLimits(max_attribute_length=limit))
    tp.add_span_processor(SimpleSpanProcessor(exp))
    tr = tp.get_tracer("unicode-study")
    for value in batch:
        with tr.start_as_current_span("chat") as s:
            s.set_attribute(KEY, value)
            s.set_attribute("gen_ai.usage.input_tokens", 7)   # sentinel: an unrelated attribute
    spans = exp.get_finished_spans()

    # real OTLP bytes, then decode them back
    raw = encode_spans(spans).SerializeToString()
    req = ExportTraceServiceRequest()
    req.ParseFromString(raw)
    out = []
    for rs in req.resource_spans:
        for ss in rs.scope_spans:
            for sp in ss.spans:
                attrs = {kv.key: anyvalue(kv.value) for kv in sp.attributes}
                out.append((attrs.get(KEY), attrs.get("gen_ai.usage.input_tokens"),
                            sp.dropped_attributes_count))
    tp.shutdown()
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limits", default=",".join(map(str, DEFAULT_LIMITS)))
    ap.add_argument("--max-texts", type=int, default=0)
    ap.add_argument("--out", default="results/sweep.jsonl")
    a = ap.parse_args()
    limits = [int(x) for x in a.limits.split(",")]

    texts = [json.loads(l) for l in (HERE / "results/corpus.jsonl").open(encoding="utf-8")]
    if a.max_texts:
        texts = texts[:a.max_texts]
    forms = ["nested", "json_literal", "json_escaped"]
    out = (HERE / a.out)
    out.parent.mkdir(parents=True, exist_ok=True)

    t0, n = time.time(), 0
    with out.open("w", encoding="utf-8") as f:
        for form in forms:
            values = [M.rep(r["text"], form) for r in texts]
            for limit in limits:
                for rec, src_val, got in zip(texts, values, emit(values, limit)):
                    kept, sentinel, dropped = got
                    text = rec["text"]
                    src_len = len(src_val) if isinstance(src_val, str) else None
                    content, parses = recover(kept, form)
                    row = dict(id=rec["id"], lang=rec["lang"], script=rec["script"], src=rec["src"],
                               form=form, limit=limit, chars=len(text), src_len=src_len,
                               kept_len=(len(kept) if isinstance(kept, str) else None),
                               content_kept=len(content),
                               exact=(content == text),
                               parses=parses,
                               split_cluster=M.splits_cluster(text, len(content)),
                               sentinel_ok=(sentinel == 7), dropped=dropped)
                    f.write(json.dumps(row, ensure_ascii=False) + "\n")
                    n += 1
                print(f"  {form:13s} limit {limit:5d}  {n:8d} spans  {time.time()-t0:6.1f}s", flush=True)
    print(f"\n{n} rows -> {out}  in {time.time()-t0:.1f}s")


if __name__ == "__main__":
    main()

"""Does anything already in the ecosystem solve this?

Each candidate is exercised against the real SDK or the real cutting rule and scored on three
questions: is the user's text preserved, is it cut on a grapheme boundary, and can a consumer
tell that something was removed. The point is to rule candidates out, not to advocate one.

    python mitigations.py          -> results/mitigations.json + a printed table
"""
import json, pathlib, sys, unicodedata
sys.path.insert(0, str(pathlib.Path(__file__).parent))

from opentelemetry.sdk.trace import TracerProvider, SpanLimits
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.exporter.otlp.proto.common.trace_encoder import encode_spans
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest

import measure as M
from sweep import anyvalue

HERE = pathlib.Path(__file__).parent
LIMIT = 128


def corpus():
    return [json.loads(l) for l in (HERE / "results/corpus.jsonl").open(encoding="utf-8")]


def roundtrip(setup, limit=LIMIT):
    """Run `setup(tracer)` under a span limit and give back the decoded spans."""
    exp = InMemorySpanExporter()
    tp = TracerProvider(span_limits=SpanLimits(max_attribute_length=limit))
    tp.add_span_processor(SimpleSpanProcessor(exp))
    setup(tp.get_tracer("mitigations"))
    req = ExportTraceServiceRequest()
    req.ParseFromString(encode_spans(exp.get_finished_spans()).SerializeToString())
    out = []
    for rs in req.resource_spans:
        for ss in rs.scope_spans:
            for sp in ss.spans:
                out.append(dict(attrs={kv.key: anyvalue(kv.value) for kv in sp.attributes},
                                events=[dict(name=e.name,
                                             attrs={kv.key: anyvalue(kv.value) for kv in e.attributes})
                                        for e in sp.events],
                                dropped=sp.dropped_attributes_count))
    tp.shutdown()
    return out


# --- candidates ----------------------------------------------------------

def c_escaped_json(texts):
    """Today's common choice: the messages as an ASCII-escaped JSON string."""
    def go(tr):
        for t in texts:
            with tr.start_as_current_span("chat") as s:
                s.set_attribute("gen_ai.input.messages", M.rep(t, "json_escaped"))
    return [M.recover_escaped(r["attrs"].get("gen_ai.input.messages", "")) for r in roundtrip(go)]


def c_literal_json(texts):
    """The same JSON but with the characters left alone."""
    def go(tr):
        for t in texts:
            with tr.start_as_current_span("chat") as s:
                s.set_attribute("gen_ai.input.messages", M.rep(t, "json_literal"))
    return [M.recover_literal(r["attrs"].get("gen_ai.input.messages", "")) for r in roundtrip(go)]


def c_structured(texts):
    """Structured attribute value instead of a serialised string."""
    def go(tr):
        for t in texts:
            with tr.start_as_current_span("chat") as s:
                s.set_attribute("gen_ai.input.messages", M.rep(t, "nested"))
    out = []
    for r in roundtrip(go):
        v = r["attrs"].get("gen_ai.input.messages")
        try:
            out.append(v[0]["parts"][0]["content"])
        except Exception:
            out.append("")
    return out


def c_nfc(texts):
    """Normalise to NFC first, so composed forms do not spend extra code points."""
    def go(tr):
        for t in texts:
            with tr.start_as_current_span("chat") as s:
                s.set_attribute("gen_ai.input.messages",
                                M.rep(unicodedata.normalize("NFC", t), "nested"))
    out = []
    for r in roundtrip(go):
        v = r["attrs"].get("gen_ai.input.messages")
        try:
            out.append(v[0]["parts"][0]["content"])
        except Exception:
            out.append("")
    return out


def c_event(texts):
    """Carry the message on a span event rather than a span attribute."""
    def go(tr):
        for t in texts:
            with tr.start_as_current_span("chat") as s:
                s.add_event("gen_ai.user.message", {"content": t})
    return [(r["events"][0]["attrs"].get("content", "") if r["events"] else "") for r in roundtrip(go)]


def c_raise_limit(texts):
    """Set no limit at all in the SDK."""
    def go(tr):
        for t in texts:
            with tr.start_as_current_span("chat") as s:
                s.set_attribute("gen_ai.input.messages", M.rep(t, "nested"))
    out = []
    for r in roundtrip(go, limit=None):
        v = r["attrs"].get("gen_ai.input.messages")
        try:
            out.append(v[0]["parts"][0]["content"])
        except Exception:
            out.append("")
    return out


def c_rule(name):
    """A producer that cuts the text itself before handing it over."""
    f = M.RULES[name]
    def run(texts):
        def go(tr):
            for t in texts:
                with tr.start_as_current_span("chat") as s:
                    s.set_attribute("gen_ai.input.messages", M.rep(f(t, LIMIT), "nested"))
        out = []
        for r in roundtrip(go):
            v = r["attrs"].get("gen_ai.input.messages")
            try:
                out.append(v[0]["parts"][0]["content"])
            except Exception:
                out.append("")
        return out
    return run


def c_marked(texts):
    """Cut on a grapheme boundary and say so, with the original length and a digest."""
    def go(tr):
        for t in texts:
            d = M.digest_record(t, LIMIT)
            with tr.start_as_current_span("chat") as s:
                s.set_attribute("gen_ai.input.messages", M.rep(d["content"], "nested"))
                s.set_attribute("gen_ai.input.truncated", d["truncated"])
                s.set_attribute("gen_ai.input.original_chars", d["original_chars"])
                s.set_attribute("gen_ai.input.sha256", d["original_sha256"])
    out = []
    for r in roundtrip(go):
        v = r["attrs"].get("gen_ai.input.messages")
        try:
            out.append((v[0]["parts"][0]["content"], r["attrs"].get("gen_ai.input.truncated")))
        except Exception:
            out.append(("", None))
    return out


CANDIDATES = [
    ("JSON string, escaped",      c_escaped_json, False),
    ("JSON string, literal",      c_literal_json, False),
    ("structured value",          c_structured,   False),
    ("structured + NFC first",    c_nfc,          False),
    ("span event",                c_event,        False),
    ("no SDK limit",              c_raise_limit,  False),
    ("producer cut: chars",       c_rule("chars (spec)"),     False),
    ("producer cut: utf16",       c_rule("utf16 units"),      False),
    ("producer cut: utf8 bytes",  c_rule("utf8 bytes"),       False),
    ("producer cut: grapheme",    c_rule("grapheme/chars"),   False),
    ("grapheme + marker",         c_marked,       True),
]


def main():
    rows = corpus()
    report = {}
    print(f"{'mechanism':26s} {'lang':5s} {'full':>6s} {'split':>6s} {'flagged':>8s}")
    for name, fn, marked in CANDIDATES:
        report[name] = {}
        for lang in ("en", "si", "hi", "ko", "am"):
            texts = [r["text"] for r in rows if r["lang"] == lang and r["src"] == "parallel"][:400]
            if not texts:
                continue
            got = fn(texts)
            if marked:
                kept = [g[0] for g in got]; flags = [g[1] for g in got]
            else:
                kept = got; flags = [None] * len(got)
            full = sum(k == t for k, t in zip(kept, texts))
            split = sum(M.splits_cluster(t, len(k)) for k, t in zip(kept, texts))
            lost = [i for i, (k, t) in enumerate(zip(kept, texts)) if k != t]
            flagged = sum(1 for i in lost if flags[i]) if marked else 0
            d = dict(n=len(texts), full=full, split=split,
                     detectable=(flagged == len(lost) and len(lost) > 0) or len(lost) == 0,
                     mean_kept=round(sum(len(k) for k in kept) / len(kept), 1))
            report[name][lang] = d
            print(f"{name:26s} {lang:5s} {full:5d}/{len(texts)} {split:6d} "
                  f"{('yes' if d['detectable'] else 'no'):>8s}")
    (HERE / "results/mitigations.json").write_text(json.dumps(report, indent=1))
    print("\n-> results/mitigations.json")


if __name__ == "__main__":
    main()

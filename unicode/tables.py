"""Emit the LaTeX table bodies the paper \rows{}-includes."""
import collections, json, pathlib, statistics as st

HERE = pathlib.Path(__file__).parent

def sweep_rows():
    """Read results/sweep.jsonl, or the shipped gzip of it if the plain file is absent."""
    import gzip, json, pathlib
    d = pathlib.Path(__file__).parent / "results"
    p = d / "sweep.jsonl"
    op = p.open(encoding="utf-8") if p.exists() else gzip.open(d / "sweep.jsonl.gz", "rt", encoding="utf-8")
    with op as f:
        return [json.loads(l) for l in f]

T = HERE / "results/tables"; T.mkdir(parents=True, exist_ok=True)
rows = sweep_rows()
NAME = {"am": "Amharic", "ar": "Arabic", "bn": "Bengali", "el": "Greek", "en": "English",
        "fr": "French", "he": "Hebrew", "hi": "Hindi", "ja": "Japanese", "ko": "Korean",
        "ne": "Nepali", "ru": "Russian", "si": "Sinhala", "sw": "Swahili", "te": "Telugu",
        "vi": "Vietnamese", "yo": "Yoruba", "zh": "Chinese", "ta": "Tamil"}
SCRIPT = {r["lang"]: r["script"] for r in rows}
FORMS = ("nested", "json_literal", "json_escaped")

agg = collections.defaultdict(list)
chars = collections.defaultdict(list)
for r in rows:
    if r["src"] == "parallel":
        agg[(r["form"], r["limit"], r["lang"])].append(r)
        if r["limit"] == 4096 and r["form"] == "nested":
            chars[r["lang"]].append(r["chars"])
langs = sorted(chars, key=lambda L: (SCRIPT[L], NAME[L]))
limits = sorted({r["limit"] for r in rows})


def pct(rs, key):
    return 100 * sum(x[key] for x in rs) / len(rs)


# Table 1: what arrives whole at a limit of 128, and how often the cut lands inside a cluster
out = []
for L in langs:
    cells = [f"{pct(agg[(f, 128, L)], 'exact'):.1f}" for f in FORMS]
    sp = pct(agg[("json_escaped", 128, L)], "split_cluster")
    out.append(f"{NAME[L]} & {SCRIPT[L]} & {st.median(chars[L]):.0f} & "
               + " & ".join(cells) + f" & {sp:.1f} \\\\")
(T / "headline.tex").write_text("\n".join(out) + "\n")

# Table 2: the smallest limit at which 95% of that language's questions arrive whole
out = []
for L in langs:
    cells = []
    for f in FORMS:
        hit = next((x for x in limits if pct(agg[(f, x, L)], "exact") >= 95), None)
        cells.append(str(hit) if hit else f"$>${limits[-1]}")
    out.append(f"{NAME[L]} & {SCRIPT[L]} & " + " & ".join(cells) + " \\\\")
(T / "threshold.tex").write_text("\n".join(out) + "\n")

# Table 3: does any existing mechanism solve it
m = json.loads((HERE / "results/mitigations.json").read_text())
ORDER = ["JSON string, escaped", "JSON string, literal", "structured value", "structured + NFC first",
         "span event", "producer cut: chars", "producer cut: utf16", "producer cut: utf8 bytes",
         "producer cut: grapheme", "grapheme + marker", "no SDK limit"]
out = []
for k in ORDER:
    d = m[k]
    en, si = d["en"], d["si"]
    out.append(f"{k} & {en['full']*100//en['n']} & {si['full']*100//si['n']} & "
               f"{si['split']*100//si['n']} & {'yes' if si['detectable'] else 'no'} \\\\")
(T / "mechanisms.tex").write_text("\n".join(out) + "\n")

# Table 4: the same measurement on text that is not an exam question
src = collections.defaultdict(list)
for r in rows:
    if r["limit"] == 128 and r["form"] == "json_escaped":
        src[(r["src"], r["lang"])].append(r)
LBL = {("parallel", "en"): "Exam questions, English",
       ("parallel", "si"): "Exam questions, Sinhala",
       ("native", "si"): "Volunteer-written Sinhala",
       ("prose", "si"): "Wikipedia prose, Sinhala",
       ("prose", "ta"): "Wikipedia prose, Tamil"}
out = []
for k, lbl in LBL.items():
    rs = src[k]
    out.append(f"{lbl} & {len(rs)} & {pct(rs,'exact'):.1f} & {pct(rs,'split_cluster'):.1f} & "
               f"{sum(x['content_kept'] for x in rs)/len(rs):.1f} \\\\")
(T / "bysource.tex").write_text("\n".join(out) + "\n")

# numbers quoted in the prose
bad = [r for r in rows if not r["exact"]]
facts = dict(texts=len({r["id"] for r in rows}), spans=len(rows), truncated=len(bad),
             dropped_nonzero=sum(1 for r in bad if r["dropped"]),
             sentinel_intact=sum(1 for r in bad if r["sentinel_ok"]),
             unparseable=sum(1 for r in bad if not r["parses"]),
             splits=sum(1 for r in bad if r["split_cluster"]),
             langs=len(langs))
(T / "facts.json").write_text(json.dumps(facts, indent=1))
print(json.dumps(facts, indent=1))
print("\n-- headline --"); print((T / "headline.tex").read_text())
print("-- mechanisms --"); print((T / "mechanisms.tex").read_text())

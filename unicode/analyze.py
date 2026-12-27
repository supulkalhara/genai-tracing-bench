"""Turn results/sweep.jsonl and results/mitigations.json into the paper's tables."""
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
print(f"{len(rows):,} sweep rows")

SCRIPT = {}
for r in rows:
    SCRIPT[r["lang"]] = r["script"]


def w(name, text):
    (T / name).write_text(text)
    print(f"\n### {name}\n{text}")


# ---- 1. corpus description, with the per-language cost of each representation
by_lang = collections.defaultdict(list)
for r in rows:
    if r["limit"] == 4096 and r["form"] == "nested" and r["src"] == "parallel":
        by_lang[r["lang"]].append(r["chars"])
lines = ["lang script n med_chars"]
for lang in sorted(by_lang):
    lines.append(f"{lang} {SCRIPT[lang]} {len(by_lang[lang])} {st.median(by_lang[lang]):.0f}")
w("corpus.txt", "\n".join(lines))


# ---- 2. what fraction of each language survives intact at each limit, per representation
out = ["form limit lang script n exact_pct mean_content_kept split_pct parse_pct"]
agg = collections.defaultdict(list)
for r in rows:
    if r["src"] != "parallel":
        continue
    agg[(r["form"], r["limit"], r["lang"])].append(r)
for (form, limit, lang), rs in sorted(agg.items()):
    n = len(rs)
    out.append(f"{form} {limit} {lang} {SCRIPT[lang]} {n} "
               f"{100*sum(x['exact'] for x in rs)/n:.1f} "
               f"{sum(x['content_kept'] for x in rs)/n:.1f} "
               f"{100*sum(x['split_cluster'] for x in rs)/n:.1f} "
               f"{100*sum(x['parses'] for x in rs)/n:.1f}")
w("survival.txt", "\n".join(out[:1]) + "\n" + f"({len(out)-1} rows written)")
(T / "survival.txt").write_text("\n".join(out))


# ---- 3. headline table: limit 128, every language, three representations
print("\n### limit 128, parallel corpus, % of questions recovered whole")
hdr = f"{'lang':5s}{'script':12s}{'chars':>6s}" + "".join(f"{f:>15s}" for f in ("nested", "json_literal", "json_escaped")) + f"{'split%':>8s}"
lines = [hdr]
for lang in sorted(by_lang):
    cells, split = [], 0
    for form in ("nested", "json_literal", "json_escaped"):
        rs = agg[(form, 128, lang)]
        cells.append(100 * sum(x["exact"] for x in rs) / len(rs))
        if form == "json_escaped":
            split = 100 * sum(x["split_cluster"] for x in rs) / len(rs)
    lines.append(f"{lang:5s}{SCRIPT[lang]:12s}{st.median(by_lang[lang]):6.0f}"
                 + "".join(f"{c:14.1f}%" for c in cells) + f"{split:7.1f}%")
w("headline128.txt", "\n".join(lines))


# ---- 4. the limit each language needs for 95% of its questions to arrive whole
print("\n### smallest limit at which 95% of questions survive")
lines = [f"{'lang':5s}{'script':12s}" + "".join(f"{f:>14s}" for f in ("nested", "json_literal", "json_escaped"))]
limits = sorted({r["limit"] for r in rows})
for lang in sorted(by_lang):
    cells = []
    for form in ("nested", "json_literal", "json_escaped"):
        hit = next((L for L in limits
                    if sum(x["exact"] for x in agg[(form, L, lang)]) / len(agg[(form, L, lang)]) >= 0.95), None)
        cells.append(str(hit) if hit else f">{limits[-1]}")
    lines.append(f"{lang:5s}{SCRIPT[lang]:12s}" + "".join(f"{c:>14s}" for c in cells))
w("threshold95.txt", "\n".join(lines))


# ---- 5. silence: how often a truncated span still looks healthy
bad = [r for r in rows if not r["exact"]]
print(f"\n### {len(bad):,} truncated spans: "
      f"dropped_attributes_count nonzero in {sum(1 for r in bad if r['dropped'])}, "
      f"sentinel attribute intact in {sum(1 for r in bad if r['sentinel_ok']):,}")
(T / "silence.txt").write_text(
    f"truncated_spans {len(bad)}\ndropped_count_nonzero {sum(1 for r in bad if r['dropped'])}\n"
    f"sentinel_intact {sum(1 for r in bad if r['sentinel_ok'])}\n"
    f"json_unparseable {sum(1 for r in bad if not r['parses'])}\n"
    f"cluster_split {sum(1 for r in bad if r['split_cluster'])}\n")


# ---- 6. native and prose sources, to show it is not an artefact of exam questions
print("\n### by source (limit 128, json_escaped)")
lines = [f"{'src':9s}{'lang':5s}{'n':>6s}{'exact%':>9s}{'split%':>9s}{'mean kept':>11s}"]
src_agg = collections.defaultdict(list)
for r in rows:
    if r["limit"] == 128 and r["form"] == "json_escaped":
        src_agg[(r["src"], r["lang"])].append(r)
for (s, lang), rs in sorted(src_agg.items()):
    if lang not in ("si", "ta", "en"):
        continue
    lines.append(f"{s:9s}{lang:5s}{len(rs):6d}{100*sum(x['exact'] for x in rs)/len(rs):8.1f}%"
                 f"{100*sum(x['split_cluster'] for x in rs)/len(rs):8.1f}%"
                 f"{sum(x['content_kept'] for x in rs)/len(rs):11.1f}")
w("bysource.txt", "\n".join(lines))

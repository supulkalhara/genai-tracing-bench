"""Do the three SDKs agree? Writes results/tables/sdks.tex and prints the comparison."""
import collections, json, pathlib

HERE = pathlib.Path(__file__).parent
T = HERE / "results/tables"; T.mkdir(parents=True, exist_ok=True)


def load(name, cp_key=None, extra=()):
    """Read results/<name>, or the shipped gzip of it if the plain file is absent."""
    import gzip
    p = HERE / "results" / name
    op = p.open(encoding="utf-8") if p.exists() else gzip.open(str(p) + ".gz", "rt", encoding="utf-8")
    out = {}
    with op as f:
        for l in f:
            r = json.loads(l)
            out[(r["id"], r["limit"])] = r
    return out


py = load("sdk-python.jsonl", "kept_cp")
go = load("sdk-go.jsonl", "kept_runes")
nd = load("sdk-node.jsonl", "kept_cp")
keys = sorted(set(py) & set(go) & set(nd))
agree = sum(1 for k in keys if py[k]["kept_cp"] == go[k]["kept_runes"] == nd[k]["kept_cp"])
exact_agree = sum(1 for k in keys if py[k]["exact"] == go[k]["Exact" if "Exact" in go[k] else "exact"] == nd[k]["exact"])
print(f"basic multilingual plane: {len(keys):,} comparisons, identical retained length in {agree:,} "
      f"({100*agree/len(keys):.2f}%)")

# supplementary plane
pyn = load("nonbmp-python.jsonl", "kept_cp")
gon = load("nonbmp-go.jsonl", "kept_runes")
ndn = load("nonbmp-node.jsonl", "kept_cp")
nkeys = sorted(set(pyn) & set(gon) & set(ndn))
trunc = [k for k in nkeys if not pyn[k]["exact"]]
half = sum(1 for k in trunc if ndn[k]["kept_cp"] * 2 == pyn[k]["kept_cp"] * 2 - pyn[k]["kept_cp"])
lone = sum(1 for k in nkeys if ndn[k]["lone_surrogate"])
pylone = sum(1 for k in nkeys if pyn[k]["lone_surrogate"])
print(f"supplementary plane: {len(trunc)} truncated comparisons; "
      f"node keeps fewer code points in {sum(1 for k in trunc if ndn[k]['kept_cp'] < pyn[k]['kept_cp'])}; "
      f"unpaired surrogate emitted by node in {lone}, by python in {pylone}, by go in "
      f"{sum(1 for k in nkeys if not gon[k]['valid_utf8'])}")

rows = []
rows.append(f"Python 1.46.2 & code points & {'yes'} & 64 & no \\\\")
rows.append(f"Go 1.40.0 & runes (code points) & {'yes'} & 64 & no \\\\")
rows.append(f"JavaScript 2.x & UTF-16 code units & for BMP only & 32 & yes \\\\")
(T / "sdks.tex").write_text("\n".join(rows) + "\n")

facts = dict(bmp_comparisons=len(keys), bmp_identical=agree,
             nonbmp_truncated=len(trunc),
             node_keeps_fewer=sum(1 for k in trunc if ndn[k]["kept_cp"] < pyn[k]["kept_cp"]),
             node_lone_surrogate=lone, python_lone_surrogate=pylone,
             go_invalid_utf8=sum(1 for k in nkeys if not gon[k]["valid_utf8"]))
(T / "sdkfacts.json").write_text(json.dumps(facts, indent=1))
print(json.dumps(facts, indent=1))

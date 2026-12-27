"""Append whatever fetch_corpus.py did not get. Safe to rerun: it only asks for languages
that are short of the target, and it appends to results/corpus.jsonl."""
import collections, json, pathlib, sys, time, urllib.parse, urllib.request

B = "https://datasets-server.huggingface.co/"
OUT = pathlib.Path(__file__).parent / "results" / "corpus.jsonl"
WANT_PARALLEL = {"en": "Latin", "fr": "Latin", "vi": "Latin", "sw": "Latin", "yo": "Latin",
                 "ru": "Cyrillic", "el": "Greek", "he": "Hebrew", "ar": "Arabic",
                 "si": "Sinhala", "te": "Telugu", "hi": "Devanagari", "ne": "Devanagari",
                 "bn": "Bengali", "am": "Ethiopic", "ko": "Hangul", "ja": "Japanese", "zh": "Han"}
N_PARALLEL, N_PROSE = 400, 250


def get(path, tries=6, **q):
    url = B + path + "?" + urllib.parse.urlencode(q)
    for i in range(tries):
        try:
            with urllib.request.urlopen(url, timeout=120) as r:
                return json.load(r)
        except Exception as e:
            if i == tries - 1:
                print(f"    give up {str(e)[:60]}", flush=True)
                return None
            time.sleep(3 * (i + 1))


def rows(dataset, config, split, n, start=0):
    out, off = [], start
    while len(out) < n:
        r = get("rows", dataset=dataset, config=config, split=split, offset=off, length=min(100, n - len(out)))
        if not r or not r.get("rows"):
            break
        out += [x["row"] for x in r["rows"]]
        off += 100
        time.sleep(0.4)
    return out


have = collections.Counter()
if OUT.exists():
    for line in OUT.open(encoding="utf-8"):
        r = json.loads(line)
        have[(r["src"], r["lang"])] += 1

added = []
for lang, script in WANT_PARALLEL.items():
    n = have[("parallel", lang)]
    if n >= N_PARALLEL:
        continue
    print(f"parallel {lang} has {n}, fetching {N_PARALLEL - n}", flush=True)
    for i, r in enumerate(rows("CohereLabs/Global-MMLU", lang, "test", N_PARALLEL - n, start=n)):
        t = (r.get("question") or "").strip()
        if t:
            added.append(dict(src="parallel", lang=lang, script=script, id=f"gmmlu-{lang}-{n+i}", text=t))

for lang, script in (("si", "Sinhala"), ("ta", "Tamil")):
    n = have[("prose", lang)]
    if n >= N_PROSE:
        continue
    print(f"prose {lang} has {n}, fetching {N_PROSE - n}", flush=True)
    for i, r in enumerate(rows("wikimedia/wikipedia", f"20231101.{lang}", "train", N_PROSE - n, start=n)):
        t = " ".join((r.get("text") or "").split())[:600].strip()
        if len(t) > 80:
            added.append(dict(src="prose", lang=lang, script=script, id=f"wiki-{lang}-{n+i}", text=t))

with OUT.open("a", encoding="utf-8") as f:
    for r in added:
        f.write(json.dumps(r, ensure_ascii=False) + "\n")
print(f"\nappended {len(added)}", flush=True)

"""Fetch the multilingual corpus from the Hugging Face datasets-server (rows API, no local dataset copies).

Three sources, all public:
  parallel  CohereLabs/Global-MMLU   the same exam questions in many languages (controlled comparison)
  native    CohereLabs/aya_dataset   Sinhala questions written by volunteers, not translated
  prose     wikimedia/wikipedia      long-form Sinhala and Tamil article text

Writes results/corpus.jsonl with one record per text: {src, lang, script, id, text}.
"""
import json, pathlib, sys, time, urllib.parse, urllib.request

B = "https://datasets-server.huggingface.co/"
OUT = pathlib.Path(__file__).parent / "results" / "corpus.jsonl"

# language -> script label. Chosen to span UTF-8 width (1, 2 and 3 bytes per character),
# combining-mark behaviour and Hangul composition.
PARALLEL = {
    "en": "Latin", "fr": "Latin", "vi": "Latin", "sw": "Latin", "yo": "Latin",
    "ru": "Cyrillic", "el": "Greek", "he": "Hebrew", "ar": "Arabic",
    "si": "Sinhala", "ta": None, "te": "Telugu", "hi": "Devanagari", "ne": "Devanagari",
    "bn": "Bengali", "am": "Ethiopic", "ko": "Hangul", "ja": "Japanese", "zh": "Han",
}
PARALLEL = {k: v for k, v in PARALLEL.items() if v}   # Global-MMLU has no Tamil config
N_PARALLEL = 400          # rows per language
N_NATIVE = 500            # Aya Sinhala rows
N_PROSE = 300             # Wikipedia articles per language


def get(path, tries=4, **q):
    url = B + path + "?" + urllib.parse.urlencode(q)
    for i in range(tries):
        try:
            with urllib.request.urlopen(url, timeout=90) as r:
                return json.load(r)
        except Exception as e:
            if i == tries - 1:
                print(f"  give up: {str(e)[:70]}", file=sys.stderr)
                return None
            time.sleep(2 * (i + 1))


def rows(dataset, config, split, n, where=None):
    """Page through the rows API, 100 at a time."""
    out, off = [], 0
    while len(out) < n:
        q = dict(dataset=dataset, config=config, split=split, offset=off, length=min(100, n - len(out)))
        r = get("filter", where=where, **q) if where else get("rows", **q)
        if not r or not r.get("rows"):
            break
        out += [x["row"] for x in r["rows"]]
        off += 100
    return out[:n]


def main():
    recs = []
    for lang, script in PARALLEL.items():
        got = rows("CohereLabs/Global-MMLU", lang, "test", N_PARALLEL)
        for i, r in enumerate(got):
            t = (r.get("question") or "").strip()
            if t:
                recs.append(dict(src="parallel", lang=lang, script=script, id=f"gmmlu-{lang}-{i}", text=t))
        print(f"parallel {lang:3s} {script:11s} {len(got):4d}")

    got = rows("CohereLabs/aya_dataset", "default", "train", N_NATIVE,
               where="\"language_code\"='sin'")
    for i, r in enumerate(got):
        t = (r.get("inputs") or "").strip()
        if t:
            recs.append(dict(src="native", lang="si", script="Sinhala", id=f"aya-si-{i}", text=t))
    print(f"native   si  Sinhala     {len(got):4d}")

    for lang, script in (("si", "Sinhala"), ("ta", "Tamil")):
        got = rows("wikimedia/wikipedia", f"20231101.{lang}", "train", N_PROSE)
        for i, r in enumerate(got):
            # first paragraph only: long enough to truncate, short enough to stay a text sample
            t = " ".join((r.get("text") or "").split())[:600].strip()
            if len(t) > 80:
                recs.append(dict(src="prose", lang=lang, script=script, id=f"wiki-{lang}-{i}", text=t))
        print(f"prose    {lang:3s} {script:11s} {len(got):4d}")

    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", encoding="utf-8") as f:
        for r in recs:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"\n{len(recs)} texts -> {OUT}  ({OUT.stat().st_size/1e6:.2f} MB)")


if __name__ == "__main__":
    main()

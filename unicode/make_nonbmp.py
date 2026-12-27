"""A small fixture of text outside the basic multilingual plane.

Every character here costs one code point but two UTF-16 code units, so it is where a
code-point limit and a code-unit limit stop agreeing. Written here rather than fetched,
because no public corpus of ours contains supplementary-plane text.
"""
import json, pathlib

OUT = pathlib.Path(__file__).parent / "results" / "nonbmp.jsonl"
# U+1D7xx maths letters, U+1E900 Adlam (Guinea), U+11100 Chakma (Bangladesh), U+10480 Osmanya
SETS = {
    "emoji":      ("Supplementary", "".join(chr(0x1F600 + i % 60) for i in range(200))),
    "emoji_zwj":  ("Supplementary", "\U0001F469\u200D\U0001F469\u200D\U0001F467 " * 40),
    "adlam":      ("Adlam", "".join(chr(0x1E900 + i % 30) for i in range(200))),
    "chakma":     ("Chakma", "".join(chr(0x11103 + i % 30) for i in range(200))),
    "osmanya":    ("Osmanya", "".join(chr(0x10480 + i % 20) for i in range(200))),
    "math":       ("Supplementary", "".join(chr(0x1D400 + i % 50) for i in range(200))),
}
recs = []
for name, (script, text) in SETS.items():
    for i, n in enumerate((40, 80, 120, 200)):
        recs.append(dict(src="nonbmp", lang=name, script=script, id=f"nonbmp-{name}-{i}",
                         text=text[:n]))
OUT.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in recs), encoding="utf-8")
print(f"{len(recs)} fixtures -> {OUT}")
for r in recs[:1]:
    t = r["text"]
    print(f"  example {r['lang']}: {len(t)} code points, {len(t.encode('utf-16-le'))//2} UTF-16 units, "
          f"{len(t.encode('utf-8'))} bytes")

"""Shared measurement helpers: what a span attribute keeps, and where a cut lands.

Everything here is exercised against the real OpenTelemetry Python SDK in sweep.py; the pure functions
are used for the mechanism comparison, where the point is the cutting rule rather than the SDK.
"""
import hashlib, json, unicodedata
import regex   # \X = extended grapheme cluster (UAX #29)

WRAPPER = '[{"role":"user","parts":[{"type":"text","content":""}]}]'   # compact, 56 characters


def message(text):
    """The GenAI convention's input-message shape, as a Python object."""
    return [{"role": "user", "parts": [{"type": "text", "content": text}]}]


def rep(text, form):
    """Serialise the message in one of the three representations a producer may choose."""
    if form == "nested":
        return message(text)                                   # structured AnyValue, no wrapper cost
    if form == "json_literal":
        return json.dumps(message(text), ensure_ascii=False, separators=(",", ":"))
    if form == "json_escaped":
        return json.dumps(message(text), ensure_ascii=True, separators=(",", ":"))   # every non-ASCII -> \uXXXX
    raise ValueError(form)


def graphemes(s):
    return regex.findall(r"\X", s)


def boundaries(s):
    """Character offsets at which a grapheme cluster starts, plus len(s)."""
    out, i = [0], 0
    for g in graphemes(s):
        i += len(g)
        out.append(i)
    return out


def splits_cluster(s, n):
    """True if cutting s to n characters lands inside a grapheme cluster."""
    return 0 < n < len(s) and n not in set(boundaries(s))


# ---- cutting rules -------------------------------------------------------
# Each takes the full string and a limit, and returns what a producer would keep.

def cut_chars(s, n):
    """The specification's rule: count every character as one."""
    return s[:n]


def cut_utf16(s, n):
    """Count UTF-16 code units, as a JVM or JavaScript runtime measures a string length."""
    out = []
    used = 0
    for ch in s:
        w = 2 if ord(ch) > 0xFFFF else 1
        if used + w > n:
            break
        out.append(ch); used += w
    return "".join(out)


def cut_bytes(s, n):
    """Count UTF-8 bytes, as several vendors document their limit."""
    b = s.encode("utf-8")[:n]
    while b:
        try:
            return b.decode("utf-8")
        except UnicodeDecodeError:
            b = b[:-1]          # never emit a broken code point
    return ""


def cut_grapheme(s, n):
    """Largest prefix of whole grapheme clusters within n characters."""
    out, used = [], 0
    for g in graphemes(s):
        if used + len(g) > n:
            break
        out.append(g); used += len(g)
    return "".join(out)


def cut_grapheme_bytes(s, n):
    """Largest prefix of whole grapheme clusters within n UTF-8 bytes."""
    out, used = [], 0
    for g in graphemes(s):
        w = len(g.encode("utf-8"))
        if used + w > n:
            break
        out.append(g); used += w
    return "".join(out)


RULES = {
    "chars (spec)": cut_chars,
    "utf16 units": cut_utf16,
    "utf8 bytes": cut_bytes,
    "grapheme/chars": cut_grapheme,
    "grapheme/bytes": cut_grapheme_bytes,
}


def digest_record(text, n):
    """Offload: keep a cut plus enough metadata for a consumer to know what is missing."""
    kept = cut_grapheme(text, n)
    return {"content": kept,
            "truncated": len(kept) < len(text),
            "original_chars": len(text),
            "original_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]}


def stats(text):
    return dict(chars=len(text),
                non_ascii=sum(1 for c in text if ord(c) > 127),
                utf8=len(text.encode("utf-8")),
                utf16=sum(2 if ord(c) > 0xFFFF else 1 for c in text),
                graphemes=len(graphemes(text)),
                nfc_chars=len(unicodedata.normalize("NFC", text)),
                nfd_chars=len(unicodedata.normalize("NFD", text)))


def recover_escaped(kept):
    """Salvage the content field from an ASCII-escaped JSON string that may be cut short."""
    i = kept.find('"content":"')
    if i < 0:
        return ""
    body = kept[i + 11:]
    while body:
        try:
            return json.loads('"' + body + '"')
        except Exception:
            body = body[:-1]
    return ""


def recover_literal(kept):
    i = kept.find('"content":"')
    if i < 0:
        return ""
    body = kept[i + 11:]
    try:
        return json.loads('"' + body + '"')
    except Exception:
        return body.split('"')[0]

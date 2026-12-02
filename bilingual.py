"""Telegram layout rule (user, 2026-12-02): Arabic and English never share a line.

    "💰 TP¹: أغلق ربعاً والوقف للدخول · close 25%, stop to entry"
becomes
    "💰 TP¹: أغلق ربعاً والوقف للدخول"
    "💰 TP¹: close 25%, stop to entry"

split(text) is applied once, in every Telegram send function, so @@ cards, follow-ups and reports all get it.
Lines that are only Arabic or only English are left as they are. A mixed pair is followed by a blank line,
so each Arabic/English pair reads as its own block.
"""
import re

AR = re.compile(r"[؀-ۿݐ-ݿﭐ-﷿ﹰ-﻿]")
UNITS = {"pips", "pip", "oz", "usd", "xauusd", "usoil", "wti", "vs", "ok"}
SEP = re.compile(r"\s+[·/|]\s+")


def _kind(tok):
    """ar, en, or n (neutral: numbers, emoji, symbols, codes like XAUUSD, TP¹, SL, UTC, @3530.4)."""
    if AR.search(tok):
        return "ar"
    letters = re.sub(r"[^A-Za-z]", "", tok)
    if letters.lower() in UNITS:
        return "n"
    if len(letters) >= 2 and not letters.isupper():
        return "en"
    if letters.lower() in ("a", "i"):
        return "en"
    return "n"


def _split_line(line):
    if not AR.search(line):
        return [line]
    toks = line.split()
    if not any(_kind(t) == "en" for t in toks):
        return [line]
    # shared head: leading neutral tokens (emoji, "TP¹:", "😮SL") go on both lines
    head = []
    for t in toks:
        if _kind(t) != "n":
            break
        head.append(t)
    body = line.split(None, len(head))[len(head)] if len(head) < len(toks) else ""
    ar, en = [], []
    for seg in SEP.split(body):
        st = seg.split()
        kinds = {_kind(t) for t in st}
        # a run of numbers/codes closing a one-language segment (a price, "TP² 3657.0") goes on both lines
        tail = []
        while len(st) > 1 and _kind(st[-1]) == "n":
            tail.insert(0, st.pop())
        share = tail if any(re.search(r"\d", t) for t in tail) else []
        if "ar" in kinds and "en" not in kinds:
            ar += st + tail
            en += share
        elif "en" in kinds and "ar" not in kinds:
            en += st + tail
            ar += share
        elif "ar" not in kinds and "en" not in kinds:
            ar += st + tail
            en += st + tail
        else:  # one segment mixes both: split by word, numbers and symbols go with the word before them
            for t in st + tail:
                k = _kind(t)
                if k == "n":  # numbers, emoji, arrows: both lines
                    ar.append(t)
                    en.append(t)
                else:
                    (ar if k == "ar" else en).append(t)
    clean = lambda ws: re.sub(r"\(\s*\)|\(\s*$|^\s*\)", "", " ".join(head + ws)).strip()
    a, e = _balance(clean(ar)), _balance(clean(en))
    return [a, e] if AR.search(a) and re.search(r"[a-z]", e) else [line]


def _balance(s):
    """Drop a bracket left open or closed by the split."""
    if s.count("(") > s.count(")"):
        s = s.replace("(", "", s.count("(") - s.count(")"))
    while s.count(")") > s.count("("):
        i = s.find(")")
        s = s[:i] + s[i + 1:]
    return re.sub(r"\s{2,}", " ", s).strip()


def split(text):
    if not text or not AR.search(text):
        return text
    out = []
    for line in text.split("\n"):
        parts = _split_line(line)
        if len(parts) == 2:
            if out and out[-1] != "":
                out.append("")
            out += parts + [""]
        else:
            out.append(line)
    while out and out[-1] == "":
        out.pop()
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out))


if __name__ == "__main__":
    import recom_track
    plan = {"side": "buy", "entry": 3641.0, "stop": 3633.0, "t1": 3649.0, "t2": 3657.0, "t3": 3665.0,
            "close_by": 1796212800, "close_why": "market"}
    print(split(recom_track.card_text(plan, "XAUUSD", True)))
    print("-----")
    print(split("TP¹ 3649.0 ✅ +80 pips\n👏🎉 مبروك Congrats! ➡️ الهدف التالي · next TP² 3657.0"
                "\n🔒 الوقف إلى الدخول · stop moved to entry 3641.0: no loss now"
                "\n✅ 3641.0 تم التنفيذ / filled\n⌛ أُلغيت، لم يُنفَّذ / cancelled, not filled"))

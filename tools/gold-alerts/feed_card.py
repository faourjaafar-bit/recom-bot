"""Per-feed record card for java_recomm: each feed's own track record (calls, win rate, R, pips; week, month, all).

  .venv/bin/python feed_card.py            # print the card, send nothing
  .venv/bin/python feed_card.py owner      # send it to the owner's chat (check the look first)
  .venv/bin/python feed_card.py send       # post it to java_recomm by hand (Mac, through post_recom.py)

WEEKLY (user 2026-12-12: "Yes, weekly"): market_events calls weekly() at the Friday gold close in the cloud, after
the open calls are closed, so the week's record is complete. On the Mac TELEGRAM_RECOM_ID is hidden, so weekly()
posts nothing there and the card can never go out twice.

Idea taken from goldtraderdan.com (2026-12-12): one separate, public record per signal feed.
It reads the closed calls recom_track already keeps (recom_history.json); the feed is the key's tag
(GOLDMAH|3723.0|... -> GOLDMAH). Gold only (rule 12-04). Every closed call counts, losses included:
a win is r > 0. Pips = (exit - entry) in the trade's direction, 1 pip = $0.10. Rows are numbers and
codes only, so bilingual.split leaves them on one line.
"""
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
PATHS = [os.path.join(HERE, "cloud-repo", "state", "recom_history.json"), os.path.join(HERE, "cache", "recom_history.json")]
ACTIVE_DAYS = 14  # a feed with no closed call in this many days is left off the card
MIN_CALLS = 3


def history():
    """The newest copy of the closed-call history (the cloud writes one, the Mac the other)."""
    have = [p for p in PATHS if os.path.exists(p)]
    if not have:
        return []
    return json.load(open(max(have, key=os.path.getmtime), encoding="utf-8"))


def when(t):
    return t.get("closed") or t.get("posted") or 0


def pips(t):
    if "entry" not in t or t.get("exit") is None:
        return 0.0
    d = t["exit"] - t["entry"]
    return (d if t.get("side") == "buy" else -d) * 10


def stat(calls):
    n = len(calls)
    w = sum((t.get("r") or 0) > 0 for t in calls)
    return {"n": n, "win": round(100 * w / n) if n else 0, "r": sum(t.get("r") or 0 for t in calls),
            "pips": sum(pips(t) for t in calls)}


def feeds(now=None):
    now = now or time.time()
    d = datetime.fromtimestamp(now, timezone.utc)
    week0 = (d - timedelta(days=d.weekday())).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    month0 = d.replace(day=1, hour=0, minute=0, second=0, microsecond=0).timestamp()
    by = {}
    for t in history():
        tag = t["key"].split("|")[0]
        if tag.startswith("GOLD"):
            by.setdefault(tag, []).append(t)
    out = []
    for tag, calls in by.items():
        if len(calls) < MIN_CALLS or now - max(when(t) for t in calls) > ACTIVE_DAYS * 86400:
            continue
        out.append({"tag": tag, "all": stat(calls), "week": stat([t for t in calls if when(t) >= week0]),
                    "month": stat([t for t in calls if when(t) >= month0])})
    return sorted(out, key=lambda f: -f["all"]["r"])


def row(s):
    icon = "🟢▲" if s["r"] > 0 else "🔴▼" if s["r"] < 0 else "⚪"
    return f"{icon} {s['n']} ☑ {s['win']}% · {s['r']:+.2f}R · {s['pips']:+.0f} pips"


def card(now=None):
    fs = feeds(now)
    if not fs:
        return ""
    lines = ["📒 سجل كل مصدر (ذهب، كل الصفقات المغلقة بما فيها الخاسرة)",
             "📒 Record per feed (gold, every closed call, losses included)", ""]
    for f in fs:
        wk = f" (7⃣ {f['week']['r']:+.2f}R)" if f["week"]["n"] else ""
        lines.append(f"#{f['tag']} {row(f['all'])}{wk}")
    lines.append("")
    lines += ["☑ عدد الصفقات، % نسبة الرابحة، R = الربح مقابل المخاطرة، 7⃣ هذا الأسبوع",
              "☑ calls, % winners, R = profit against risk, 7⃣ this week"]
    return "\n".join(lines)


def weekly():
    """Post the card to java_recomm from the cloud. Returns True when sent."""
    import gold_alerts as ga
    import recom_track
    chan = ga.load_env(ga.ENV_PATH).get("TELEGRAM_RECOM_ID")
    text = card()
    if not chan or not text:
        return False
    recom_track.post(chan, text)
    return True


def main():
    text = card()
    mode = sys.argv[1] if len(sys.argv) > 1 else "show"
    if mode == "show" or not text:
        return print(text or "no closed gold calls yet")
    cmd = [sys.executable, os.path.join(HERE, "post_recom.py"), text] + (["--owner"] if mode == "owner" else [])
    if mode not in ("owner", "send"):
        return print("use: show | owner | send")
    subprocess.run(cmd, check=True)


if __name__ == "__main__":
    main()

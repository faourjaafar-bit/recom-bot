"""Deep liquidity-sweep entry (Jorge Martinelli reel), PAPER forward test. Owner's private chat only, never java_recomm.

Why (2026-12-12): skills_test_1212.py put the reel's rules through GATE on gold. Only the sweep of the DEEPER swing
low passed all three sets: +0.37R tuning (151 trades) / +0.24R unseen Bybit (44) / +0.49R unseen Yahoo (34), win ~42%.
On real-time OANDA spot it had only 14 trades (+0.27R), too few to post from (critique 9: only tested bots post), so
the user said "Yes, paper test".

The rule, exactly as tested (gene sweep_l0 / with / ldn_ny / 80 pips / 3R / 48 bars):
  - break of structure: a 5-min close beyond the latest confirmed swing high (low for sells)
  - liquidity = the swing low that came BEFORE that high (the low that created it), if it is below the pullback low
  - within 8 hours price sweeps that low and a candle closes back above it within 3 bars -> BUY at that close
  - only with the EMA50/EMA200 trend, 07:00-17:00 UTC (London + New York)
  - stop 80 pips ($8), target 3R ($24), out at the close of the 48th bar (4 hours). Cost $0.30 per trade.
The trade is re-walked from its entry bar every run with a fixed stop and target, so the same bars always give the
same answer (critique 14). A signal is taken only when its candle closed in the last 15 minutes; older ones count as
"missed" so the score is honest about late runs. Ends after 30 closed trades or 2027-01-29 with a verdict.
  python3 sweep_paper.py run      # cloud_run calls it at each 5-min close
  python3 sweep_paper.py status
  python3 sweep_paper.py dry      # print what it would do now, send nothing, save nothing
"""
import json
import os
import sys
import time
from datetime import datetime, timezone

import bilingual
import breed
import gold_alerts as ga
import tvbars

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, "cache", "sweep_paper.json")
TV, COST = "OANDA:XAUUSD", 0.30
RISK, RR, HOLD = 8.0, 3.0, 48           # 80 pips, 3R, 48 five-minute bars
HOURS = range(7, 17)                    # UTC: London + New York
FRESH = 15 * 60                         # take a signal only this soon after its candle closed
START_DAY, END_DAY, MAX_TRADES = "2026-12-14", "2027-01-29", 30
K = 3                                   # swing pivot: K bars each side


def sweeps(b, P):
    """+1 / -1 on the bar that reclaims the swept deep liquidity level, with the level. Same logic as
    skills_test_1212.structure (sweep_l0). No look-ahead: a pivot at p is only known at p + K."""
    n = len(b)
    sig, lvl = [0] * n, [None] * n
    SH, SL = [], []  # confirmed swings: [idx, price, broken]
    st = {1: None, -1: None}
    for i in range(K * 2, n):
        p = i - K
        win = b[p - K:p + K + 1]
        if b[p]["h"] == max(x["h"] for x in win):
            SH.append([p, b[p]["h"], False])
        if b[p]["l"] == min(x["l"] for x in win):
            SL.append([p, b[p]["l"], False])
        if i < 210:
            continue
        x, c = b[i], b[i]["c"]
        for d, piv, opp in ((1, SH, SL), (-1, SL, SH)):
            s = st[d]
            lo_k = "l" if d > 0 else "h"
            beyond = (lambda a, lv: a < lv) if d > 0 else (lambda a, lv: a > lv)
            back = (lambda a, lv: a > lv) if d > 0 else (lambda a, lv: a < lv)
            if piv and not piv[-1][2] and back(c, piv[-1][1]):  # break of structure
                sw = piv[-1]
                sw[2] = True
                seg = [y[lo_k] for y in b[sw[0]:i + 1]]
                l1 = min(seg) if d > 0 else max(seg)
                l0 = next((q for j, q, _ in reversed(opp) if j < sw[0]), None)
                if l0 is not None and not beyond(l0, l1):
                    l0 = None
                s = st[d] = {"i": i, "l0": l0, "p0": None}
                continue
            if not s:
                continue
            if i - s["i"] > 96:
                st[d] = None
                continue
            lv = s["l0"]
            if lv is None or s["p0"] == "done":
                if lv is not None and beyond(c, lv):
                    st[d] = None
                continue
            if s["p0"] is None and beyond(x[lo_k], lv):
                s["p0"] = i
            if s["p0"] is not None:
                if back(c, lv):
                    sig[i], lvl[i] = d, lv
                    s["p0"] = "done"
                elif i - s["p0"] >= 3:
                    s["p0"] = "done"
    return sig, lvl


def walk(t, b, now):
    """Exit of trade t on closed bars: ('open', None) or (why, price). Stop first on a tie, as in the backtest."""
    d, k = t["side"], 0
    for y in b:
        if y["ts"] <= t["ts"]:
            continue
        if y["ts"] + 300 > now:  # still forming
            break
        k += 1
        if (y["l"] <= t["stop"]) if d > 0 else (y["h"] >= t["stop"]):
            return "stop", t["stop"]
        if (y["h"] >= t["tgt"]) if d > 0 else (y["l"] <= t["tgt"]):
            return "target", t["tgt"]
        if k >= HOLD:
            return "time", y["c"]
    return "open", None


def board(st):
    rs = [h["r"] for h in st["done"]]
    if not rs:
        return "لا صفقات بعد · no trades yet"
    w = sum(r > 0 for r in rs)
    return (f"{len(rs)} صفقات، {w} رابحة، {sum(rs):+.2f}R · {len(rs)} trades, {w} wins, {sum(rs):+.2f}R"
            + (f" ({st['missed']} missed)" if st.get("missed") else ""))


def tell(text):
    env = ga.load_env(ga.ENV_PATH)
    chat = env.get("TELEGRAM_CHAT_ID")
    if not chat:
        print("no owner chat:", text)
        return
    data = ga.urllib.parse.urlencode({"chat_id": chat, "text": bilingual.split(text)}).encode()
    ga.urllib.request.urlopen(f"https://api.telegram.org/bot{env['TELEGRAM_BOT_TOKEN']}/sendMessage", data, timeout=20)


def run(now=None, send=True, save=True):
    now = now or time.time()
    st = json.load(open(STATE)) if os.path.exists(STATE) else {"open": None, "done": [], "ended": False, "seen": 0, "missed": 0}
    say = tell if send else print
    today = datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m-%d")
    if st["ended"]:
        return st
    b = [x for x in tvbars.bars(TV, "5", n=1000) if x["ts"] + 300 <= now]  # closed bars only
    t = st["open"]
    if t:
        why, px = walk(t, b, now)
        if why != "open":
            r = (t["side"] * (px - t["entry"]) - COST) / RISK
            st["done"].append(dict(t, exit=px, why=why, r=round(r, 2), out=b[-1]["ts"]))
            st["open"] = t = None
            mark = "🟢▲" if r > 0 else "🔴▼"
            why_ar = {"stop": "ضرب الوقف", "target": "وصل الهدف", "time": "انتهت 4 ساعات"}[why]
            why_en = {"stop": "stop hit", "target": "target hit", "time": "4 hours up"}[why]
            say(f"📝 اختبار ورقي (لك فقط) · Paper test (owner only)\n"
                f"GOLD {'BUY' if st['done'][-1]['side'] == 1 else 'SELL'} {st['done'][-1]['entry']:.2f} → {px:.2f} {mark} {r:+.2f}R\n"
                f"{why_ar} · {why_en}\n{board(st)}")
    if not t and START_DAY <= today <= END_DAY and len(st["done"]) < MAX_TRADES and len(b) > 300:
        P = breed.prep(b)
        sig, lvl = sweeps(b, P)
        last_out = st["done"][-1]["out"] if st["done"] else 0
        for i in range(len(b) - 4, len(b)):  # the newest closed bars (a late run may still catch a fresh one)
            x, d = b[i], sig[i]
            if not d or x["ts"] <= max(st["seen"], last_out) or P["hour"][i] not in HOURS:
                continue
            if d != (1 if P["e50"][i] > P["e200"][i] else -1):
                continue
            st["seen"] = x["ts"]
            if now - (x["ts"] + 300) > FRESH:
                st["missed"] += 1
                continue
            t = st["open"] = {"ts": x["ts"], "side": d, "entry": x["c"], "stop": x["c"] - d * RISK,
                              "tgt": x["c"] + d * RR * RISK, "level": lvl[i]}
            say(f"📝 اختبار ورقي (لك فقط، غير منشور) · Paper test (owner only, not posted)\n"
                f"GOLD {'BUY 🟢▲' if d == 1 else 'SELL 🔴▼'} {t['entry']:.2f}\n"
                f"SL {t['stop']:.2f}  TP {t['tgt']:.2f} (3R)\n"
                f"كُسحت سيولة {lvl[i]:.2f} ثم عاد السعر · liquidity at {lvl[i]:.2f} swept and reclaimed\n"
                f"مع الاتجاه، خروج بعد 4 ساعات · with the trend, out after 4 hours")
            break
    if not st["open"] and (len(st["done"]) >= MAX_TRADES or today > END_DAY):
        rs = [h["r"] for h in st["done"]]
        avg = sum(rs) / len(rs) if rs else 0
        ok = len(rs) >= 20 and avg >= 0.05
        say(f"📝 انتهى الاختبار الورقي لكسح السيولة · Deep-sweep paper test finished\n{board(st)}\n"
            f"المتوسط {avg:+.2f}R للصفقة · average {avg:+.2f}R per trade\n"
            + ("🟢▲ إيجابي: يستحق قرارك للنشر · positive: ready for your decision on posting" if ok
               else "🔴▼ غير كافٍ: لا يُنشر · not enough: do not post"))
        st["ended"] = True
    if save:
        os.makedirs(os.path.dirname(STATE), exist_ok=True)
        json.dump(st, open(STATE, "w"), indent=1)
    return st


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "run":
        run()
    elif cmd == "dry":
        st = run(send=False, save=False)
        print("open:", st["open"], "|", board(st))
    else:
        st = json.load(open(STATE)) if os.path.exists(STATE) else {"open": None, "done": []}
        print(json.dumps(st["open"], indent=1), "\n", board(st))

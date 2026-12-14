"""@@ = a call RIGHT NOW for t.me/java_recomm: gold + the 2 strongest stock setups, each a chart + buy/sell card.

  .venv/bin/python recom_now.py send   # @@: GOLD + OIL, to java_recomm (add --stocks for 2 stock calls)
Runs by itself every 5 minutes (launchd com.jaafar.goldalerts.atat); it posts when a symbol has no open call and
its market is open. Open calls get a live price reply every 5 minutes from recom_track.watch().
  .venv/bin/python recom_now.py test   # build charts and captions, post nothing
  .venv/bin/python recom_now.py track  # only the live follow-up of the open calls, to java_recomm
Every "send" ends with the live follow-up of all open calls (recom_track.py).

Unlike recom.py (which waits for the tested signals), this always gives a direction, from a vote:
  gold  : daily trend (50/200-day) + intraday momentum (30-min, session VWAP) + RSI stretch + FreeLLMAPI news
  stocks: daily trend + 5-day momentum + RSI stretch, best scores first; news "against" = skipped, 2 are posted
Entry at the market price, stop 1.5 x ATR (gold 1-hour, stocks daily, capped at 5%), targets 1R / 2R / 3R.
Gold is held up to 24 hours, stocks up to 10 days. These calls are analysis, NOT a tested strategy, and every
card says so with its confidence (how many of the votes agree). Info only, not financial advice.
"""
import json
import os
import sys
import time
from datetime import datetime, timezone

import candle_read as cr
import gold_alerts as ga
import pulse
import recom
import recom_track
import zone_plan as zp

HERE = os.path.dirname(os.path.abspath(__file__))
CONF = {"ar": {3: "عالية", 2: "متوسطة", 1: "منخفضة", 0: "منخفضة"}, "en": {3: "high", 2: "medium", 1: "low", 0: "low"}}


def atr(bars, n=14):
    tr = [max(x["h"], p["c"]) - min(x["l"], p["c"]) for p, x in zip(bars[-n - 1:-1], bars[-n:])]
    return sum(tr) / len(tr)


SCALP = {"GC=F": 5.0, "CL=F": 0.5}  # 50 pips: gold 1 pip = $0.10, oil $0.01
# 2026-11-30 (user: "yes, apply both"): after a stop-out, wait COOLDOWN_MIN before the next call on that market, and
# skip the two worst cells of the re-breed (gold Asia BUY, oil London BUY: -2.1R and -3.0R since 26 Nov).
COOLDOWN_MIN = 60
PAUSE_CELLS = {("GC=F", "buy", "asia"), ("CL=F", "buy", "ldn")}


def session_of(ts):
    h = datetime.fromtimestamp(ts, timezone.utc).hour
    return "asia" if h >= 23 or h < 7 else "ldn" if h < 13 else "ny" if h < 20 else "late"


def in_cooldown(sym, now):
    """True when the last closed call on this market was a stop-out less than COOLDOWN_MIN ago."""
    hist = recom_track.load(recom_track.HIST, [])
    done = [t for t in hist if t.get("sym") == sym and t.get("closed")]
    if not done:
        return False
    last = max(done, key=lambda t: t["closed"])
    return last.get("r", 0) < 0 and now - last["closed"] < COOLDOWN_MIN * 60

# GOLD ONLY (user, 2026-12-02: "no more oil no nvda, i didnt like the loss rate of it, only gold from now on"; oil 13 calls -1.72R, NVDA 3 calls -1.51R)
PAUSED = {"NVDA", "CL=F"}  # user, 2026-11-27 ("Yes, switch"): 1 win in 3 calls and unreliable open prices
COMMOD = {"GC=F": ("GOLD", "XAUUSD", "🥇"), "CL=F": ("OIL", "USOIL", "🛢️"), "NVDA": ("NVDA", "NVDA", "🟩🧠🎮")}  # @@ = gold + oil (user, 2026-11-23)


def market_mode(sym="GC=F"):
    """TRENDING vs CHOPPY now (user 2026-12-07). Kaufman efficiency ratio on the last 8 closed 15-min candles:
      >= 0.45 trending -> hold TP2/TP3 | <= 0.22 choppy -> book all at TP1 | else normal -> claim."""
    try:
        b = [x for x in zp.yahoo_bars(sym, "1d", "15m") if x.get("c")]
        c = [x["c"] for x in b[-9:]]
        if len(c) < 9:
            return "normal", None, "", ""
        net = abs(c[-1] - c[0]); path = sum(abs(c[i] - c[i - 1]) for i in range(1, len(c))) or 1e-9
        er = net / path
    except Exception as e:
        ga.log(f"market_mode failed: {e}"); return "normal", None, "", ""
    if er >= 0.45:
        return "trending", "hold", "📈 سوق مستقر (اتجاه واضح): نتابع للأهداف TP2/TP3", "📈 Stable (clear trend): hold for TP2 / TP3"
    if er <= 0.22:
        return "choppy", "tp1", "⚠️ سوق متذبذب: خذ الربح عند TP1 فوراً (الوصول لـ TP2/TP3 صعب)", "⚠️ Choppy market: take profit at TP1 now (TP2/TP3 unlikely)"
    return "normal", None, "⚖️ سوق عادي: قاعدة claim (ربع عند TP1، الباقي TP2/TP3)", "⚖️ Normal market: claim rule (¼ at TP1, rest to TP2/TP3)"


def gold_call(sym="GC=F"):
    """Gold or oil call from the DESK (desk.py: 2 agents, the Hunter votes and Risk vetoes).
    Returns None when the desk says no call (not enough agreement, or Risk vetoed)."""
    import desk
    dk = desk.decide(sym)
    if not dk["side"]:
        print(f"{sym}: desk says NO CALL, score {dk['score']}, veto: {dk['veto'] or 'none'}")
        return None
    side, px = dk["side"], dk["px"]
    d = 1 if side == "buy" else -1
    # never post an entry that is not the live price (2026-11-25: two NVDA sells at yesterday's 155.38 close while
    # NVDA traded near 142 were booked as instant wins)
    import live
    tv = desk.TV_BARS.get(sym) or live.tv_symbol(sym)
    q = live.quote(tv) if tv else None
    if not q or abs(px - q["close"]) / q["close"] > 0.004:
        print(f"{sym}: NO CALL, entry {px} is not the live price {q and q['close']}")
        ga.log(f"recom_now {sym} stale entry {px} vs live {q and q.get('close')}: no call")
        return None
    import live_recom
    import breed
    plan = breed.plan(sym, side, px, live_recom.stop_dist(sym, desk.bars(sym)))  # the live bot's stop + tested target
    h1 = [x for x in zp.yahoo_bars(sym, "1mo", "60m")]
    for x in h1:
        x["lab"] = datetime.fromtimestamp(x["ts"], timezone.utc).strftime("%d %H:%M")
    tag, name, icon = COMMOD[sym]
    _mm = market_mode(sym)  # choppy->TP1, trending->hold (user 2026-12-07)
    return {"key": f"{tag}NOW|{round(px, 2)}|{datetime.now(timezone.utc):%m%d%H%M}", "sym": sym, "bars": h1, "n": 40,
            "plan": plan, "agree": abs(round(dk["score"])), "desk": dk, "size": dk.get("size", 1.0), "hold": 4 * 3600,
            "names": (name, name), "title": f"{tag} ({name}) · 1-hour", "icon": icon, "label": name,
            "horizon": ("خلال 4 ساعات", "within 4 hours"), "gold": sym == "GC=F",
            "manage": _mm[1], "mode_note": (_mm[2] + "\n" + _mm[3]) if _mm[2] else ""}


def look(sym):
    import flow
    return flow.STOCK_LOOK.get(sym, ("📈",))[0]


def names(sym):
    import flow
    _, en, ar = flow.STOCK_LOOK.get(sym, ("📈", sym, sym))
    return (f"{ar} ({sym})", f"{en} ({sym})")


def stock_calls(cfg):
    rows = []
    for sym in cfg.get("stocks", []):
        try:
            a = cr.read(sym)
            bars = zp.yahoo_bars(sym, "6mo", "1d")
        except Exception as e:
            ga.log(f"recom_now {sym} failed: {e}")
            continue
        if len(bars) < 30:
            continue
        mom = (bars[-1]["c"] - bars[-6]["c"]) / bars[-6]["c"]
        votes = {"daily": {"UP": 1, "DOWN": -1}.get(a["trend"], 0), "mom": 1 if mom > 0.01 else -1 if mom < -0.01 else 0,
                 "rsi": 1 if a["rsi"] < 30 else -1 if a["rsi"] > 70 else 0}
        score = sum(votes.values())
        if score == 0:
            continue
        rows.append((abs(score), abs(mom), sym, a, bars, votes, mom))
    rows.sort(reverse=True)
    out = []
    for _, _, sym, a, bars, votes, mom in rows:
        side = "buy" if sum(votes.values()) > 0 else "sell"
        d = 1 if side == "buy" else -1
        px = bars[-1]["c"]
        plan = recom.levels(side, px, px - d * min(1.5 * atr(bars), 0.05 * px))  # stop at most 5% away
        for x in bars:
            x["lab"] = x["d"][5:]
        out.append({"key": f"{sym}NOW|{round(px, 2)}|{datetime.now(timezone.utc):%m%d}", "sym": sym, "bars": bars,
                    "n": 45, "plan": plan, "agree": sum(1 for v in votes.values() if v == d),
                    "why": (f"الاتجاه {'صاعد' if votes['daily'] > 0 else 'هابط' if votes['daily'] < 0 else 'مختلط'}"
                            f" · 5 أيام {100 * mom:+.1f}% · RSI {a['rsi']:.0f}",
                            f"trend {a['trend'].lower()} · 5 days {100 * mom:+.1f}% · RSI {a['rsi']:.0f}"),
                    "hold": 10 * 86400, "names": names(sym), "look": look(sym), "title": f"{sym} · daily",
                    "horizon": ("خلال 10 أيام", "within 10 days"), "gold": False})
    return out


def card(c, news=None):
    """The channel card (user's sample): side + symbol + entry zone, the 3 targets, the stop. No other info."""
    return recom_track.card_text(c["plan"], c.get("label") or c["sym"], c["gold"], c.get("icon"))


def send_card(chan, path, text):
    return recom.send_photo(chan, path, text)


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "test"
    if mode == "track":
        live_followup(ga.load_env(ga.ENV_PATH).get("TELEGRAM_RECOM_ID"))
        return
    cfg = json.load(open(os.path.join(HERE, "config.json"), encoding="utf-8"))
    ga.LANG = zp.LANG = "ar"
    calls = []
    op = recom_track.load(recom_track.OPEN, {})
    busy = {t["sym"] for t in op.values() if t.get("kind") != "plan"}  # one open call per symbol (a plan does not count)
    chan = ga.load_env(ga.ENV_PATH).get("TELEGRAM_RECOM_ID")
    now = datetime.now(timezone.utc).timestamp()
    for sym in COMMOD:  # gold, then oil
        if sym in PAUSED:
            print(sym, "paused")
            continue
        try:
            if sym in busy and mode == "send" and chan and market_shifted(sym, chan):
                busy.discard(sym)  # closed on a total market shift: a fresh call in the new direction follows
            last = zp.yahoo_bars(sym, "1d", "5m")
            if not last or now - last[-1]["ts"] > 15 * 60:  # market closed: no call on a stale price
                print(sym, "market closed")
                continue
            if sym in busy:
                repost_gold(op, chan, mode, sym)
            elif in_cooldown(sym, now):
                print(sym, f"cooldown: last call was a stop-out under {COOLDOWN_MIN} min ago")
            else:
                c = gold_call(sym)
                if c and (sym, c["side"], session_of(now)) in PAUSE_CELLS:
                    print(sym, c["side"], "paused cell", session_of(now))
                    ga.log(f"recom_now {sym} {c['side']} skipped: paused cell {session_of(now)}")
                    c = None
                if c:
                    calls.append(c)
        except Exception as e:
            ga.log(f"recom_now {sym} failed: {e}")
    for c in calls:
        c["news"] = None
    try:
        import desk
        desk.review()  # the reviewer grades the agents on closed calls and nudges their weights
    except Exception as e:
        ga.log(f"desk review failed: {e}")
    picked = 0
    for c in (stock_calls(cfg) if "--stocks" in sys.argv else []):  # @@ = gold only (user, 2026-11-23)
        if picked == 2:
            break
        if c["sym"] in busy:
            continue
        c["news"] = recom.research(c["sym"], c["plan"]["side"])
        if c["news"] and c["news"]["verdict"] == "against":
            print("skipped (news against):", c["sym"], c["news"].get("en"))
            continue
        calls.append(c)
        picked += 1
    for c in calls:
        path = os.path.join(recom.OUT, c["key"].split("|")[0] + ".png")
        recom.chart(c["bars"], c["plan"], c["title"], path, c["n"])
        news = c["news"]
        text = card(c, news)
        if c["key"].startswith(("GOLD", "OIL")):  # one minute for slow subscribers (2026-12-03)
            text += recom_track.one_minute(c["plan"], c["gold"])
            if c.get("mode_note"):
                text += "\n" + c["mode_note"]
        if mode == "send" and chan:
            dest = chan if c["key"].startswith(("GOLD", "OIL")) else recom_track.TRADING  # stocks: java_trading
            if c["key"].startswith(("GOLD", "OIL")) and c.get("gold"):  # READY pre-alert + 1 min (user 2026-12-07)
                sa = "شراء 🟢" if c["plan"]["side"] == "buy" else "بيع 🔴"
                se = "BUY 🟢" if c["plan"]["side"] == "buy" else "SELL 🔴"
                try:
                    recom_track.post(dest, f"⚡ استعدوا — توصية ذهب {sa} قادمة خلال دقيقة قرب {c['plan']['entry']:.1f}. جهّزوا منصّاتكم.\n⚡ GET READY — a gold {se} call is coming in 1 minute near {c['plan']['entry']:.1f}. Open your platform.")
                    time.sleep(60)
                except Exception as e:
                    ga.log(f"recom_now pre-alert failed: {e}")
            ok = send_card(dest, path, text)  # java_recomm = gold / oil calls only
            ga.log(f"recom_now sent {c['key']} ok={ok}")
            if ok:
                if c.get("desk"):
                    import desk
                    desk.log_call(c["key"], c["desk"])
                    desk.mark_seen(c["sym"], c["desk"].get("bar_ts"))
                replace_plan(c["sym"] if c["sym"] != "GOLD" else "GC=F", chan)
                # FINAL VERDICT (2026-12-13) + follow-ups (2026-12-14): JAVA's own gold call -> clean card to
                # JaVaGoldtrading; vmsg = its card id for TP/SL/shift updates. Never break the @@ post.
                vmsg = None
                if c["key"].startswith("GOLD") and c.get("gold"):
                    try:
                        import verdict
                        vmsg = verdict.post(c["plan"], rule=c.get("manage") or "claim", tag=c["key"].split("|")[0])
                    except Exception as e:  # noqa: BLE001
                        ga.log(f"verdict hook (@@) failed: {e}")
                recom_track.add({"key": c["key"], "plan": c["plan"], "market": True, "hold": c["hold"], "kind": "now", "msg": ok, "vmsg": vmsg, "win_at": c["plan"].get("win_at", 3),
                                 "manage": c.get("manage"), "ysym": c["sym"] if c["sym"] != "GOLD" else "GC=F"})
            print("posted", c["key"], ok)
        else:
            print(f"[{path}]\n{text}\n")
    # java_recomm gets only the 3-line calls; results come from recom_track.watch() (congrats / hard luck)
    if mode == "send":  # trusted channels are checked every minute by recom_track watch (2026-11-25); @@ shows their status
        try:
            import channel_track
            for name in channel_track.TRIALS:
                st = recom_track.load(channel_track.trial_file(name), {"calls": [], "last_id": None})
                print(f"{channel_track.TRIALS[name]}: {len(st['calls'])} calls seen, last post {st['last_id']}")
        except Exception as e:
            ga.log(f"@@ channel check failed: {e}")


def market_shifted(sym, chan):
    """The ONLY early close (user, 2026-11-23): the market has totally shifted. That means the fresh vote points
    the other way and the open call is already down 0.5R or more, OR (2026-12-02) the Hunter fires the other way and
    the last 15-min candle closed beyond the previous one's high / low in that direction.
    The call is closed with a reply under its card and counted in the scorecard at its real result."""
    with recom_track.lock():
        op = recom_track.load(recom_track.OPEN, {})
        key, t = next(((k, v) for k, v in op.items() if v["sym"] == sym and v.get("kind") != "plan"
                       and v.get("status") != "pending"), (None, None))
        if not t:
            return False
        import desk
        dk = desk.decide(sym)
        px = dk["px"]
        r = recom_track.realized_r(t, px)  # a claim-rule relay may have booked part at TP1 / TP2
        # a total shift = the Hunter fires the other way (2-agent desk) and the call is down 0.5R or more
        h = dk["votes"].get("hunter", 0)
        opposite = (h < 0 if t["side"] == "buy" else h > 0)
        # 2026-12-02 (user: "close the deal directly based on opposite signals ... with candle changing analysis"):
        # the Hunter's opposite signal also closes the call when the 15-min candle breaks the other way. 60-day test,
        # close on the bot's own opposite signal + candle break, new call taken: gold +32.9R (= holding), oil +29.6R
        # vs +23.8R held; without the candle break it LOST (gold +25.6R), so the break is required.
        newside = "buy" if t["side"] == "sell" else "sell"
        verdict, ctxt = recom_track.candle15(sym, newside) if opposite else (None, "")
        if not opposite or (r > -0.5 and verdict != "break"):
            return False
        f = (lambda v: f"{v:.1f}") if t["gold"] else (lambda v: f"{v:.2f}")
        try:
            recom_track.post(recom_track.chan_for(t), f"🔄 تغيّر السوق بالكامل، أُغلقت عند {f(px)} {recom_track.move(t, 'en', px).split(' (')[0]}\n"
                                   f"🔄 Market shifted: closed at {f(px)}. A new call follows.\n🕯 {ctxt}", t.get("msg"))
        except Exception as e:
            ga.log(f"recom_now shift reply failed: {e}")
        hist = recom_track.load(recom_track.HIST, [])
        hist.append({"key": key, "status": "shifted", "r": round(r, 2), "closed": datetime.now(timezone.utc).timestamp(),
                     **{k: t.get(k) for k in recom_track.LEVELS}, "exit": px})
        json.dump(hist, open(recom_track.HIST, "w"), indent=1)
        del op[key]
        json.dump(op, open(recom_track.OPEN, "w"), indent=1)
        return True


def repost_gold(op, chan, mode, sym="GC=F"):
    """The gold call is still open: post its card again (fresh chart, same levels) when it has no linked message,
    so the TP / SL replies land under it. With a linked message there is nothing new to post."""
    tag, name, icon = COMMOD[sym]
    key, t = next((k, v) for k, v in op.items() if v["sym"] == sym)
    if t.get("msg"):
        print(f"{tag}: the open call is already posted and followed live; no new call")
        return
    h1 = zp.yahoo_bars(sym, "1mo", "60m")
    for x in h1:
        x["lab"] = datetime.fromtimestamp(x["ts"], timezone.utc).strftime("%d %H:%M")
    plan = {k2: t[k2] for k2 in ("side", "entry", "stop", "t1", "t2", "t3")}
    path = os.path.join(recom.OUT, f"{tag}NOW.png")
    recom.chart(h1, plan, f"{tag} ({name}) · 1-hour", path, 40)
    text = recom_track.card_text(plan, name, sym == "GC=F", icon)
    if mode != "send" or not chan:
        print(f"[{path}]\n{text}\n")
        return
    ok = recom.send_photo(chan, path, text)
    if ok:
        with recom_track.lock():
            o = recom_track.load(recom_track.OPEN, {})
            if key in o:
                o[key]["msg"] = ok
                json.dump(o, open(recom_track.OPEN, "w"), indent=1)
    print("reposted the open gold call", key, ok)


def replace_plan(sym, chan):
    """A live bot call on a market replaces that market's pending next-session plan (reply under the plan's card)."""
    with recom_track.lock():
        o = recom_track.load(recom_track.OPEN, {})
        for k, t in list(o.items()):
            if t.get("kind") == "plan" and t["sym"] == sym and t["status"] == "pending":
                try:
                    recom_track.post(recom_track.chan_for(t), "🔄 أُلغيت الخطة: توصية مباشرة جديدة · plan replaced by a new live call", t.get("msg"))
                except Exception:
                    pass
                del o[k]
        json.dump(o, open(recom_track.OPEN, "w"), indent=1)


def live_followup(chan):
    """Every @@ ends with the live follow-up of ALL open calls, gold and stocks in separate messages, java_recomm only."""
    try:
        recom_track.watch()  # any target / stop hit first, as its own live result
        msgs = recom_track.follow()
    except Exception as e:
        ga.log(f"recom_now follow-up failed: {e}")
        return
    op = recom_track.load(recom_track.OPEN, {})
    if op and all(recom_track.chan_for(t) == recom_track.TRADING for t in op.values()):
        chan = recom_track.TRADING  # only a plan / stock call is open: its follow-up belongs on java_trading
    for m in msgs:
        try:
            recom_track.post(chan, m)
            print("follow-up posted")
        except Exception as e:
            ga.log(f"recom_now follow-up send failed: {e}")


if __name__ == "__main__":
    main()

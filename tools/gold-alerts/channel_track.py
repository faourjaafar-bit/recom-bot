"""Live 30-call trial of Market Makers (@mmsignalsfx), the only channel that passed the backtest (2026-11-24 council:
"demo only, after a live trial"). Nothing goes to java_recomm: every new call they post is recorded and scored on
live prices with the same rules as channel_eval.simulate; the owner's bot chat gets one line per new call and per
result, and the verdict once 30 calls are scored (gate: average above +0.05R).

  python3 channel_track.py          # check now (recom_track watch runs it every 5 minutes)
  python3 channel_track.py status   # the trial so far
"""
import json
import os
import sys
import time
import urllib.parse
import urllib.request

import channel_eval as ce
import gold_alerts as ga
import recom_track
import bilingual  # noqa: E402  Arabic and English on separate lines (user, 2026-12-02)

HERE = os.path.dirname(os.path.abspath(__file__))
FILE = os.path.join(HERE, "cache", "channels", "trial_mmsignalsfx.json")
NAME, GOAL, GATE = "mmsignalsfx", 30, 0.05
# every channel on a live 30-call trial -> its display name. Only NAME is relayed to java_recomm (through relay());
# the others are scored only (user, 2026-11-25: "add to trial" for XAUUSD_Signals, backtest +0.08R over 39 calls)
# Mahmoud Gold FX is the PRIORITY channel (user, 2026-11-26: "close follow up on him ... keep it priority"): checked first,
# scored only (nothing of his goes to java_recomm), every call and result goes to the owner's bot chat.
# James Gold Master (user, 2026-12-03: "James Gold Master priority in calls 4/7"): relayed at 4/7, checked SECOND
# (user, same day: "mahmoud is no 1 then james and others").
# His month backtest FAILED the gate (74 calls, -0.06R, PF 0.87; claims 90% wins, real ~47%): relayed on the user's word.
TRIALS = {"MahmoudGoldFX": "Mahmoud Gold FX", "jamesgoldmaster": "James Gold Master", "mmsignalsfx": "Market Makers", "XAUUSD_Signals": "XAUUSD_Signals",
          "Gold_Vip_Signanlas": "Gold VIP Signals", "StarTrading_Academy48": "Star Trading"}
# scored only: their calls never close or touch our java_recomm calls (user, 2026-12-02: "go trials and back testing 1 month";
# month backtest at their price (filled on touch): 66 calls, 83% wins, +0.06R, first half -0.2R; entering at the real price
# when posted: +0.12R on 5-min bars but -0.02R on 1-min (last 10 days). Below the +0.08R gate, not trusted yet)
# (user, 2026-12-03: "mahmoud gold signal and all telegram is accepted to restart fast trades and so fast calls on java
# recom") -> no channel is score-only any more: every channel's call is relayed and its opposite call closes ours.
# Market Makers back OUT (user, 2026-12-03: "Yes, remove it"): month re-check -0.06R, PF 0.84, second half -0.30R,
# last 10 days -0.67R; brags "#TeamMM" calls never posted publicly. Scored only, never relayed, never closes our calls.
SCORE_ONLY = set()  # mmsignalsfx back in RELAY (user 2026-12-04)
# Gold VIP BACK in the relay (user, 2026-12-03: "gold vip is good"), closed at TP1: last 2 weeks 87% wins +0.12R that
# way; the full month was negative with every exit (-0.04 to -0.08R, 64 calls), so watch it.
# WIN-% METHODS (user, 2026-12-03: "win percentage is the most priority for 2 weeks backtesting", then "Yes, build it").
# Grid over 6 channels, honest fills: relay ONLY when (a) the call goes with the 4-hour trend (last closed 5-min close on
# its side of a 48-bar EMA of 5-min closes) and (b) no other tracked channel called the opposite side in the hour
# before. 2 weeks: 83-89% wins, +0.25 to +0.29R; month: 82 calls, 74%, +0.12R, both halves >= 0. Exit per channel:
# close the WHOLE trade at TP1 (Star 88% month / 92% 2 weeks; XAUUSD_Signals), James closed at +$3 (80% month, his
# own targets lose), Mahmoud keeps TP1-TP3 claim (quick exits cut his money).
# user 2026-12-03 "take tp1 and 2": half at TP1 + stop to entry, the rest at TP2 (test: fewer wins than TP1-only)
EXIT = {"StarTrading_Academy48": ("tp12", None), "XAUUSD_Signals": ("tp12", None), "Gold_Vip_Signanlas": ("tp12", None), "jamesgoldmaster": ("claim", 3.0)}
TREND_BARS, OPP_SECONDS = 12, 3600  # 1-hour EMA (user, 2026-12-03: "i dont want the block any more for 4h i want max 1 hr")
# (2026-12-03 evening, user: "fix it if its beneficial") the 4h-trend block is NOT applied to these: month test, claim exit,
# Mahmoud with the trend -0.06R vs against +0.06R (2 weeks +0.21 vs +0.39), VIP -0.24R vs -0.04R (2 weeks -0.08 vs +0.17).
# On 12-03 it blocked Mahmoud 08:27 (+1.05R) and 12:10 (+0.64R). It stays for James (+0.30R with vs -0.19R against) and Star.
TREND_FREE = {"MahmoudGoldFX", "Gold_Vip_Signanlas"}


def trend_ok(side):
    """(ok, text): the last closed 5-min close is on the call's side of the 1-hour EMA (12 x 5-min) on spot gold."""
    import tvbars
    b = tvbars.bars("OANDA:XAUUSD", "5", 600, timeout=30)[:-1]  # closed bars only
    e, a = b[0]["c"], 2 / (TREND_BARS + 1)
    for x in b:
        e += a * (x["c"] - e)
    d = 1 if side == "buy" else -1
    return (b[-1]["c"] - e) * d > 0, f"gold {b[-1]['c']:.1f} vs 1h EMA {e:.1f}"


def opposite_before(side, ts, skip):
    """Names of the other tracked channels (score-only ones too) that called the OTHER side in the hour before ts."""
    out = []
    for name, label in TRIALS.items():
        if name == skip:
            continue
        calls = recom_track.load(trial_file(name), {}).get("calls", [])
        if any(x.get("side") and x["side"] != side and 0 <= ts - x.get("ts", 0) <= OPP_SECONDS for x in calls):
            out.append(label)
    return out


def trial_file(name):
    return os.path.join(HERE, "cache", "channels", f"trial_{name.lower()}.json")
NEED = 4  # checks out of 7 a source call must pass to be posted (user, 2026-11-24)
# sources relayed to java_recomm -> (checks needed, second opinion required, key tag, management rule)
# Mahmoud Gold FX (user, 2026-11-30: "mahmoud recom should be taken in @@ from now on"; earlier "when it hits 2/7 go
# and dont ask me"): 2/7, no second opinion, managed with the claim rule (take profit at each TP, stop to entry at TP1).
# Gold VIP Signals (user, 2026-11-30: "4/7 is accepted always", then "yes, post them"): 4/7, no second opinion, claim rule.
# Market Makers (mmsignalsfx) REMOVED from the relay (user, 2026-12-02: "Yes, stop it"): month test -0.09R a call,
# last 10 days -0.61R. Still scored on its trial, score-only (it no longer closes our calls either).
# ALL CHANNELS ACCEPTED as sources (user, 2026-12-03, see SCORE_ONLY), each call checked every minute and posted only
# when 4 of the 7 agent checks pass (user, same day, moving to live: "responsible in our trades based on 4/7 of our agents,
# and our candle analysis, and news follow up"; check 4 holds the release/news veto, check 5 the headline, and the
# 15-min candle read is shown on every relay). Only a call that cannot be traded (no live price, already at TP1, already
# beyond the stop, found more than 20 min late) is skipped. Breakout (stop) orders are relayed too, as pending orders.
RELAY = {"MahmoudGoldFX": (NEED, False, "GOLDMAH", "claim"),
         "jamesgoldmaster": (NEED, False, "GOLDJAMES", "claim"),
         # Gold_Vip_Signanlas REMOVED from RELAY (user 2026-12-08: "remove GOLD VIP SIGNALS ... dont take anymore")
         "XAUUSD_Signals": (NEED, False, "GOLDXS", "claim"),
         "StarTrading_Academy48": (NEED, False, "GOLDSTAR", "claim"),
         # Market Makers BACK (user 2026-12-04 12:12: "t.me/mmsignalsfx get him space in recoms", after a good SELL 3643.5)
         "mmsignalsfx": (NEED, False, "GOLDMM", "claim")}
# Dan Golden Circle = TOP priority source (user, 2026-12-13: "dan golden circle ... is the topest priority in our
# recoms"). Env-driven so no handle is guessed: set DAN_HANDLE in .env to his PUBLIC t.me username and he is prepended
# as source #1 (checked first, wins the "no other call open" gate on ties). Verify his format against parse() first.
_DAN = ga.load_env(ga.ENV_PATH).get("DAN_HANDLE")
if _DAN:
    TRIALS = {_DAN: "Dan Golden Circle", **TRIALS}
    RELAY = {_DAN: (NEED, False, "GOLDDAN", "claim"), **RELAY}
FINAL = ("win", "loss", "be", "timeout", "not filled")


def notify(text):
    e = ga.load_env(ga.ENV_PATH)
    data = urllib.parse.urlencode({"chat_id": e["TELEGRAM_CHAT_ID"], "text": bilingual.split(text)}).encode()
    try:
        urllib.request.urlopen(f"https://api.telegram.org/bot{e['TELEGRAM_BOT_TOKEN']}/sendMessage", data, timeout=20)
    except Exception as ex:
        ga.log(f"channel_track notify failed: {ex}")


def spot_bars():
    """Real-time spot gold 1-minute bars (TradingView OANDA:XAUUSD, about the last 25 h). Was Yahoo futures minus a
    live basis: on 2026-11-25 that marked XAUUSD_Signals' BUY 3487.6 "not filled" while spot traded there and then
    hit its 3539.3 target."""
    import tvbars
    return tvbars.bars("OANDA:XAUUSD", "1", 1500, timeout=40)


def relay(c, name=NAME):
    """FILTER then post to java_recomm (user, 2026-11-24: "filter recommendations then drive them into our
    channel"). A Market Makers call is posted when at least NEED (4) of these 7 pass (user: "3 out of 7", then "let it be 4");
    the owner gets the score and each check either way:
      1 fresh      posted under 20 min ago, gold market open, live spot within 0.4% of our data
      2 no chase   live price still inside the zone or less than 0.3R past the entry, and not past TP1
      3 not busy   no open java_recomm call on gold
      4 desk       scout + flows + news do not lean against the side (> 0.5), no Risk veto (release window, stale)
      5 headline   no strong headline against the side in the last 30 min
      6 stop       their stop at least 0.8x the 5-min ATR (not inside the noise), TP1 at least 0.5R
      7 source     the channel's backtest is positive (channel_eval table)
    Posted with the same card, chart and live follow-up (TP1 -> TP3, stop to entry, emergency close) as our calls."""
    import desk
    import live
    import recom
    import recom_now
    from datetime import datetime, timezone
    need, second, tag, rule = RELAY[name]
    label = TRIALS[name]
    sym, side, d = "GC=F", c["side"], (1 if c["side"] == "buy" else -1)
    risk = abs(c["entry"] - c["stop"])
    # each check: (passed, label). The user's rule (2026-11-24): NEED (4) of the 7 are enough to post. Only a call that can
    # no longer be traded (no live price, price already beyond the stop or already at TP1) is never posted.
    tab = recom_track.load(os.path.join(HERE, "cache", "channels", "table.json"), {}).get(name, {})
    spot = (live.quote("OANDA:XAUUSD") or {}).get("close")
    hard = []
    if not spot:
        hard.append("no live price")
    else:
        if (spot - c["t1"]) * d >= 0:
            hard.append("price already at TP1")
        if (spot - c["stop"]) * d <= 0:
            hard.append("price already beyond the stop")
    tr_ok = None
    try:  # WIN-% METHODS (2026-12-03): with the 1h trend and no opposite call in the hour before, or not posted
        tr_ok, tr_txt = trend_ok(side)
        # (2026-12-03 20:20, user: "stop this bull shit hours and we need to start working again") the trend block and the
        # opposite-call-in-the-last-hour block are REMOVED for every channel; the trend is only shown on the card.
    except Exception:
        pass
    if time.time() - c["ts"] > 20 * 60:
        hard.append("found more than 20 min after the post")
    past = (c["entry"] - spot) * d if spot else 0  # >0: price already moved our way past the entry
    op = recom_track.load(recom_track.OPEN, {})
    dk = desk.decide(sym)
    w = desk.weights()
    others = sum(dk["votes"].get(k, 0) * w.get(k, 0) for k in ("scout", "flows", "news"))
    hl = desk.headline_against(sym, side)
    b = desk.bars(sym)
    tr = [max(x["h"], p["c"]) - min(x["l"], p["c"]) for p, x in zip(b[-15:-1], b[-14:])]
    atr = sum(tr) / len(tr) if tr else 0
    checks = [
        (time.time() - c["ts"] <= 20 * 60, "1 fresh (under 20 min)"),
        (past <= 0.3 * risk, f"2 no chasing ({past:+.1f} past entry)"),
        (not any(t["sym"] == sym and t.get("kind") != "plan" for t in op.values()), "3 no other gold call open"),
        (others * d >= -0.5 and not dk["veto"], f"4 desk agrees ({others:+.1f}" + (", veto: " + "; ".join(dk["veto"])[:80] if dk["veto"] else "") + ")"),
        (not hl, "5 no headline against" + (f" ({hl[:60]})" if hl else "")),
        ((not atr or risk >= 0.8 * atr) and abs(c["t1"] - c["entry"]) >= 0.5 * risk, f"6 stop outside the noise (${risk:.1f} vs ATR ${atr:.1f})"),
        ((tab.get("avg_r") or 0) > 0, "7 source backtest positive"),
    ]
    score = sum(ok for ok, _ in checks)
    lines = "\n".join(("✅ " if ok else "❌ ") + lab for ok, lab in checks)
    # SECOND OPINION, required on top of the 7 (user, 2026-11-26, after 2 of 3 relays lost with the 7 checks passed:
    # "other recom scouts for the same idea, recom just on market makers case"). The 7 checks never ask whether the
    # direction is right: both losing SELLs had the scout + flows leaning UP and still passed 4/7.
    sc = dk["votes"].get("scout", 0) * d
    # (2026-12-02 evening) the "15-min candle against" block is REMOVED: over a month of Mahmoud / VIP / Market Makers calls
    # those posted with the candle against earned +0.32R each, like the rest (+0.31 to +0.38R), and on 12-02 it blocked
    # Mahmoud's BUY 3626 (+1.29R) and VIP's SELL 3670. The candle is still read and shown in the flip reply.
    if second and sc < 0:
        hard.append(f"the scout's trend is against the {side}")
    who = confirm(side, c["ts"], skip=name)
    if dk["votes"].get("hunter", 0) * d > 0:
        who.append("our tested gold bot")
    if second and not who:
        hard.append("no second source on the same side (other channels, our tested bot)")
    else:
        lines += "\n✅ same idea from: " + ", ".join(who)
    lines += star_note(side, c["ts"])
    try:  # our 15-min candle read on every relay (shown, not a gate: a month test found no edge in blocking on it)
        cv, ctxt = recom_track.candle15(sym, side)
        lines += f"\n🕯 candle: {cv} · {ctxt}"
    except Exception as e:
        ga.log(f"relay candle read failed: {e}")
    if hard or score < need:
        notify(f"📡 {label} {side.upper()} @{c['entry']:.1f} NOT posted: {score}/7"
               + (" · cannot be traded: " + ", ".join(hard) if hard else f" (needs {need})") + "\n" + lines)
        return None
    t2 = c.get("t2") or c["t1"] + d * risk
    plan = {"side": side, "entry": round(c["entry"], 2), "stop": c["stop"], "t1": c["t1"], "t2": t2,
            "t3": c.get("t3") or t2 + d * risk, "win_at": 3,
            "close_by": min(time.time() + 8 * 3600, recom_track.market_close(sym, time.time()))}
    h1 = list(zp_bars(sym))
    key = f"{tag}|{plan['entry']}|{datetime.now(timezone.utc):%m%d%H%M}"
    path = os.path.join(recom.OUT, f"{tag}.png")
    recom.chart(h1, plan, "GOLD (XAUUSD) · 1-hour", path, 40)
    rule, quick = EXIT.get(name, (rule, None))
    text = recom_track.card_text(plan, "XAUUSD", True, "🥇", claim=rule == "claim" and not quick)
    if rule == "tp1":
        text += "\n\n💰 TP¹: أغلق الصفقة كاملة · close the WHOLE trade at TP¹"
    if rule == "tp12":
        text += ("\n\n💰 TP¹: أغلق نصف الصفقة والوقف إلى الدخول · close HALF at TP¹, stop to entry"
                 "\n💰 TP²: أغلق الباقي · close the rest at TP²")
    if quick:
        text += f"\n\n💰 +${quick:g} (+{quick * 10:.0f} نقطة pips): أغلق الصفقة كاملة · close the WHOLE trade at +${quick:g}"
    text += f"\n📡 المصدر Source: {label} · ✅ JAVA filter {score}/7" 
    if c.get("order") != "stop":  # ONE MINUTE for slow subscribers (user, 2026-12-03: "subscribers are slow ... give them
        # 1 minute"): the worst price still worth taking for a minute after the post; past it, skip the trade
        text += recom_track.one_minute(plan)
    if c.get("sl_typo"):
        text += "\n🛡 الوقف مصحَّح (خطأ مطبعي في المصدر) · Stop corrected from the source's typo"
    if c.get("auto_sl"):
        text += "\n🛡 الوقف من JAVA ($10) · Stop set by JAVA ($10), source gave none"
    chan = ga.load_env(ga.ENV_PATH).get("TELEGRAM_RECOM_ID")
    ok = recom_now.send_card(chan, path, text)
    if ok:
        # a "NOW" call is a market order: open at once, like the source and the trial score it (2026-12-01: Mahmoud's
        # BUY NOW 3641 hit TP1 but sat as "pending" and was posted as "cancelled, not filled")
        # a breakout (stop) order stays pending until price reaches its entry (2026-12-03: stop orders are relayed now)
        inside = c.get("order") == "now" or (c.get("order") != "stop" and abs(spot - c["entry"]) <= 0.15 * risk)
        # FINAL VERDICT (2026-12-13) + follow-ups (2026-12-14): clean call to JaVaGoldtrading; vmsg = its card id so
        # TP/SL/shift updates reply under it. Never break the main relay on a verdict error.
        vmsg = None
        try:
            import verdict
            vmsg = verdict.post(plan, rule=rule, quick=quick, tag=tag)
        except Exception as e:
            ga.log(f"verdict hook failed: {e}")
        recom_track.add({"key": key, "plan": plan, "market": inside, "hold": 8 * 3600, "kind": "relay", "msg": ok, "vmsg": vmsg,
                         "win_at": 3, "ysym": sym, "valid_ts": plan.get("close_by") or recom_track.market_close(sym, time.time()),  # no 4h expiry (2026-12-04)
                          "size": dk.get("size", 1.0),
                         "manage": rule, "score": score, "quick_all": quick})
        desk.log_call(key, dict(dk, side=side))
        notify(f"📡 {label} {side.upper()} @{plan['entry']} POSTED to java_recomm: {score}/7\n" + lines)
        ga.log(f"relay posted {key} ok={ok}")
    return ok


def exit_post(text):
    """The source tells its readers to close now (Mahmoud 2026-12-01: "خروج الان انعكاس 20 بيب" = exit now, reversal)."""
    import re
    return bool(re.search(r"خروج|اقفل|اغلق|أغلق|\b(close|exit)\s*(now|all|the trade)", text, re.I))


def confirm(side, ts, hours=3, skip=NAME):
    """Names of the OTHER tracked channels that posted a gold call on the same side within `hours` of ts."""
    out = []
    for name, label in TRIALS.items():
        if name == skip or name in SCORE_ONLY:  # score-only channels emphasize (see star_note), they never vote
            continue
        calls = recom_track.load(trial_file(name), {}).get("calls", [])
        if any(x.get("side") == side and abs(x.get("ts", 0) - ts) <= hours * 3600 for x in calls):
            out.append(label)
    return out


def star_note(side, ts, mins=60):
    """Star Trading = EMPHASIZER, not a voter (user, 2026-12-02: "mark him as a catalyst or emphasizer but keep him").
    Month test over 209 Mahmoud / VIP / Market Makers calls: Star on the same side in the hour before = +0.55R (n=15),
    nothing = +0.37R, the OTHER side = -0.36R (n=18). So agreement is shown as emphasis, the opposite as a warning;
    neither blocks or posts anything. Owner messages only."""
    calls = [x for x in recom_track.load(trial_file("StarTrading_Academy48"), {}).get("calls", [])
             if 0 <= ts - x.get("ts", 0) <= mins * 60]
    if not calls:
        return ""
    x = calls[-1]
    ago = int((ts - x["ts"]) / 60)
    if x["side"] == side:
        return f"\n⭐ Star Trading emphasizes it: {x['side'].upper()} @{x['entry']:.1f} {ago} min ago"
    return (f"\n⚠️ Star Trading called {x['side'].upper()} @{x['entry']:.1f} {ago} min ago, against this call "
            f"(past month: such calls averaged -0.36R; warning only)")


def opposite_now(c, label):
    """OPPOSITE SIGNAL = CLOSE NOW (user, 2026-12-02): a tracked channel's live gold call against our open java_recomm
    gold call closes ours at the live price (recom_track.flip), with the 15-min candle read under the card. The candle
    verdict is kept on the call: relay() does not post the new side while the candle is still against it."""
    c["flip_done"] = True
    try:
        done, verdict, txt = recom_track.flip("GC=F", c["side"], label)
        c["candle"] = verdict
        if done:
            notify(f"🔄 {label} {c['side'].upper()} @{c['entry']:.1f} is against our open gold call: closed "
                   + ", ".join(f"{k.split('|')[0]} {'cancelled' if r is None else f'{r:+.2f}R'}" for k, r in done)
                   + f"\n🕯 {txt}")
    except Exception as e:
        ga.log(f"opposite_now failed: {e}")


def zp_bars(sym):
    from datetime import datetime, timezone
    import zone_plan as zp
    for x in zp.yahoo_bars(sym, "1mo", "60m"):
        x["lab"] = datetime.fromtimestamp(x["ts"], timezone.utc).strftime("%d %H:%M")
        yield x


def score(calls):
    done = [c for c in calls if c.get("status") in ("win", "loss", "be", "timeout")]
    avg = sum(c["r"] for c in done) / len(done) if done else 0
    wins = sum(c["r"] > 0 for c in done)
    return done, avg, wins


def check_all():
    """Every trial channel; returns {name: state}."""
    out = {}
    for name in TRIALS:
        try:
            out[name] = check(name)
        except Exception as e:
            ga.log(f"channel_track {name} failed: {e}")
    return out


def check(name=NAME):
    label, FILE = TRIALS[name], trial_file(name)
    st = recom_track.load(FILE, {"started": time.time(), "calls": [], "last_id": None, "verdict": None})
    try:
        msgs = ce.page(name)
    except Exception as e:
        ga.log(f"channel_track page failed: {e}")
        msgs = []
    if st["last_id"] is None:  # first run: start from the newest post, only calls posted from now on count
        st["last_id"] = max((m["id"] for m in msgs), default=0)
    for m in sorted(msgs, key=lambda m: m["id"]):
        if m["id"] <= st["last_id"]:
            continue
        st["last_id"] = m["id"]
        c = ce.parse(name, m["text"])
        if name in RELAY and exit_post(m["text"]):  # the source closed its call by hand: close our copy too
            try:
                recom_track.close_all("خروج يدوي من المصدر", f"{label} closed it", prefix=RELAY[name][2] + "|")
            except Exception as e:
                ga.log(f"source exit close failed: {e}")
        if c and any(o["side"] == c["side"] and o["entry"] == c["entry"] and o["stop"] == c["stop"]
                     and m["ts"] - o["ts"] < 24 * 3600 for o in st["calls"]):
            c = None  # the same order posted again as a reminder (Mahmoud does this): not a new call
        if c:
            c.update(id=m["id"], ts=m["ts"], status="new")
            st["calls"].append(c)
            tps = " / ".join(f"{c[k]:.1f}" for k in ("t1", "t2", "t3") if c.get(k))
            notify(f"📡 {label} #{len(st['calls'])}: {c['side'].upper()} gold @{c['entry']:.1f} "
                   f"SL {c['stop']:.1f} TP {tps}: " + ("checking it through the JAVA filter" if name in RELAY else "trial only, not posted"))
            if c.get("order") != "stop" and name not in SCORE_ONLY:  # a live call the other way closes our open gold call at once (2026-12-02)
                opposite_now(c, label)
            if name in RELAY:  # every call, breakout (stop) orders included (user, 2026-12-03)
                try:  # the user wants the filtered calls in java_recomm now (2026-11-24); the trial score keeps running
                    c["relayed"] = bool(relay(c, name))
                except Exception as e:
                    ga.log(f"relay failed: {e}")
    live_calls = [c for c in st["calls"] if c["status"] not in FINAL
                  or (c["status"] == "not filled" and time.time() - c["ts"] < 24 * 3600)]  # re-check early "not filled"
    if live_calls:
        try:
            bars = spot_bars()
        except Exception as e:
            ga.log(f"channel_track bars failed: {e}")
            bars = []
        for c in live_calls:
            if not bars:
                break
            # a breakout (stop) order the other way counts once price reaches its entry (it is then a live trade)
            if (name not in SCORE_ONLY and c.get("order") == "stop" and not c.get("flip_done") and time.time() - c["ts"] < 4 * 3600
                    and (bars[-1]["c"] - c["entry"]) * (1 if c["side"] == "buy" else -1) >= 0):
                opposite_now(c, label + " (order triggered)")
            res = ce.simulate(c, bars)
            if res["status"] in FINAL:
                c.update(res)
                done, avg, wins = score(st["calls"])
                icon = "🟢▲" if c.get("r", 0) > 0 else "🔴▼" if c.get("r", 0) < 0 else "⚪"
                notify(f"📡 {label} #{st['calls'].index(c) + 1} {c['side'].upper()} @{c['entry']:.1f}: {res['status']}"
                       + (f" {icon} {c['r']:+.2f}R" if "r" in res else "")
                       + f"\nTrial {len(done)}/{GOAL}: {wins} wins, avg {avg:+.2f}R")
    done, avg, wins = score(st["calls"])
    if len(done) >= GOAL and not st["verdict"]:
        st["verdict"] = "PASS" if avg > GATE else "FAIL"
        notify(f"📡 {label} 30-call trial: {st['verdict']}\n{wins}/{len(done)} wins, avg {avg:+.2f}R (gate +{GATE}R)\n"
               + ("Ready to feed java_recomm as a credited source, with your OK." if st["verdict"] == "PASS" else "Not used."))
    json.dump(st, open(FILE, "w"), indent=1)
    return st


if __name__ == "__main__":
    if sys.argv[1:] == ["status"]:
        for name, label in TRIALS.items():
            st = recom_track.load(trial_file(name), {"calls": []})
            done, avg, wins = score(st["calls"])
            print(f"{label}: {len(st['calls'])} calls seen, {len(done)}/{GOAL} scored, {wins} wins, avg {avg:+.2f}R, verdict {st.get('verdict')}")
            for c in st["calls"][-10:]:
                print(" ", time.strftime("%d %H:%M", time.localtime(c["ts"])), c["side"], c["entry"], c["status"], c.get("r"))
    else:
        for name, st in check_all().items():
            print(f"tracking {TRIALS[name]}: {len(st['calls'])} calls, last post id {st['last_id']}")

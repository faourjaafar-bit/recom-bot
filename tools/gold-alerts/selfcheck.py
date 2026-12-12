"""Regression checks for every mistake the user has caught (memory: trading-critiques-never-repeat). Offline: no
network, no Telegram. Run after any change; recom_track watch runs it once a day and tells the owner if one fails.

  python3 selfcheck.py
"""
import sys
import time

import recom_track as rt


def trade(side="sell", entry=3615.6, risk=12.0):
    d = 1 if side == "buy" else -1
    return {"sym": "GC=F", "gold": True, "side": side, "entry": entry, "stop": entry - d * risk,
            "t1": entry + d * 4, "t2": entry + d * 8, "t3": entry + d * 12, "win_at": 1, "posted": 1000,
            "filled": 1000, "status": "open", "passed": 0, "hold": 10 ** 9}


def bars(prices):
    return [{"ts": 1000 + 60 * i, "o": p, "h": p + 0.2, "l": p - 0.2, "c": p} for i, p in enumerate(prices)]


def check():
    fails = []

    def ok(cond, rule):
        if not cond:
            fails.append(rule)

    # 1. follow every call to TP3 (user, 2026-11-24); 2026-11-27 rebuild: gold HOLDS to TP3 with the stop unchanged,
    # oil moves the stop to TP1 after TP2; Market Makers relays keep stop-to-entry after TP1
    t = dict(trade(), manage="hold")
    rt.step(t, bars([3615, 3611.5]))
    ok(t["status"] == "open" and t["passed"] == 1, "1: call closed at TP1 (must follow to TP3)")
    msgs = rt.short(t, ("open", 0))
    ok(any("TP²" in m for m in msgs) and any("TP³" in m for m in msgs), "1: gold TP1 reply must name TP² and say it holds for TP³")
    rt.step(t, bars([3615, 3611.5, 3607.5, 3603.5]))
    ok(t["status"] == "win" and t["passed"] == 3, "1: TP3 not reached / not reported")
    ok(abs(rt.realized_r(t, t["exit"]) - 1.0) < 0.01, "1: gold held to TP3 must book the full tested R (+1R here)")
    t = dict(trade(), manage="hold")
    rt.step(t, bars([3615, 3611.5, 3616]))
    ok(t["status"] == "open", "1: gold must NOT exit at entry after TP1 (hold to TP3, stop unchanged)")
    ok(not any("Congrats" in m or "مبروك" in m for m in rt.short(dict(trade(), manage="hold", passed=1), ("open", 0))),
       "16: no Congrats at TP1 while the full stop is still live (hold): a stop-loss message can follow it")
    ok(any("Congrats" in m for m in rt.short(dict(trade(), manage="hold", passed=3, status="win", exit=3603.6), ("open", 2))),
       "16: the last target must still say Congrats")
    # 17. claim (user, 2026-11-30): take profit at every target, never end as a loss after TP1
    t = trade()
    ok(rt.manage(t) == "claim", "17: new gold calls must use the claim rule")
    rt.step(t, bars([3615, 3611.5]))
    ok(t["status"] == "open" and rt.live_stop(t) == t["t1"], "17: after TP1 the stop must be at TP1 (stop chain, 2026-12-04)")
    ok(any("take profit" in m and "stop moved to TP¹" in m for m in rt.short(t, ("open", 0))),
       "17: the TP1 reply must say take profit and stop to TP1")
    rt.step(t, bars([3615, 3611.5, 3617]))
    ok(t["status"] == "win" and abs(rt.realized_r(t, t["exit"]) - 1 / 3) < 0.01, "17: TP1 then back must close the rest at TP1 (stop chain)")
    t = trade()
    rt.step(t, bars([3615, 3607.5]))
    ok(t["passed"] == 2 and rt.live_stop(t) == t["t2"], "17: after TP2 the stop must be at TP2 (stop chain)")
    ok("close the rest" in rt.card_text(dict(t), "XAUUSD", True), "17: the card must carry the claim steps")
    t = dict(trade(), manage="be")  # posted under stop-to-entry: a later rule change must not touch it
    rt.step(t, bars([3615, 3611.5, 3616]))
    ok(t["status"] == "win" and t.get("be"), "16: an open call must keep the rule it was posted with")
    t = trade()
    t["kind"] = "relay"
    rt.step(t, bars([3615, 3611.5, 3616]))
    ok(t["status"] == "win" and t.get("be"), "1: a Market Makers relay keeps stop-to-entry after TP1")
    t = dict(trade("buy", 80.0, 0.5), sym="CL=F", gold=False, t1=80.2, t2=80.4, t3=80.9)
    rt.step(t, bars([80.0, 80.35, 80.1]))
    ok(t["status"] == "win" and t.get("locked") and t["exit"] == 80.2, "1: oil: TP1 then a dip to TP1 closes the rest at TP1 (stop chain)")
    t = trade()
    rt.step(t, bars([3615, 3628]))
    ok(t["status"] == "loss", "1: stop before any target must be a loss")
    # 1b. the watcher calls step() every minute on the growing bar list: a bar from BEFORE TP1 that dipped below the
    # entry must not be re-read as a breakeven exit once the stop sits at the entry (2026-11-27: BUY 3640.77)
    t = trade("buy", 3640.8)
    seq = [3640.0, 3640.8, 3645.0]
    rt.step(t, bars(seq))
    rt.step(t, bars(seq + [3646.0]))
    rt.step(t, bars(seq + [3646.0, 3649.0]))
    ok(t["status"] == "open" and t["passed"] == 2, "1: re-walked pre-TP1 bar booked a fake exit")
    # 3. noise headlines never count
    import news_rt
    ok(news_rt.score("Gold prices in Pakistan climb for a second consecutive day") == {}, "3: local price noise scored")
    ok(news_rt.score("Gold Price Today: Gold slips again; 24-carat gold is available at ₹128,500 in Mumbai") == {},
       "3: Indian retail price noise scored (2026-12-12)")
    ok(news_rt.score("The New York Fed's John Williams Won't Rule Out Back-to-Back Rate Hikes").get("GC=F", 0) <= -2,
       "2: back-to-back hike headline must be strongly against gold")
    # 2. data surprise direction: a US beat is bad for gold
    import news_agent
    news_agent.calendar = lambda *a, **k: [{"title": "CB Consumer Confidence", "actual": 103.3, "forecast": 92.5,
                                            "importance": 0, "date": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 300))}]
    s = news_agent.surprises("GC=F")
    ok(s and s[0][0] < 0, "2: a US data beat must count against gold")
    ok(news_agent.release_near(time.time()) is not None, "2: release window not detected")
    # 7. relayed source calls are followed (2026-12-01: "unfollowing each call")
    import channel_eval as ce
    import channel_track as ct
    c = ce.parse("MahmoudGoldFX", "GOLD SELL NOW\n📍 Entry: 3666\n🎯 TP1: 3660\n🎯 TP2: 3653\n🛑 Stop Loss: 3679")
    ok(c and c["stop"] == 3679 and c["order"] == "now", "7: Mahmoud 'Stop Loss:' format not parsed")
    ok(ce.parse("MahmoudGoldFX", "احتمال نبيع الدهب من 3680") is None, "7: a 'maybe' note parsed as a call")
    ok(ce.parse("MahmoudGoldFX", "GOLD SELL NOW 📍 Entry: 3666 🎯 TP1: 3660 🛑 Stop Loss: 3679\n50 بيب 😂") is None,
       "7: a reposted card with a result comment taken as a new call")
    v = ce.parse("Gold_Vip_Signanlas", "#GOLD\nBUY 3593.3590.00\nTP...3598.00\nTP...3603.00\nSL...3678.00")
    ok(v and v["stop"] == 3578, "7: Gold VIP stop typo (SL 3678 on a BUY 3591.5) not fixed")
    ok(ce.parse("Gold_Vip_Signanlas", "#GOLD BUY 3632.3628.00 TP...3636.00 SL...3618.00\n#GOLD Buy\nTP 1 hit ✔️") is None,
       "7: Gold VIP 'TP 1 hit' repost taken as a new call")
    v = ce.parse("jamesgoldmaster", "Gold sell now: 3639  sl: 3649  tp 1: 3629 tp 2: 3619")
    ok(v and v["side"] == "sell" and v["entry"] == 3639 and v["stop"] == 3649 and v["t2"] == 3619 and v["order"] == "now",
       "7: James Gold Master card not read")
    ok(ce.parse("jamesgoldmaster", "DAILY PERFORMANCE 2ND NOVEMBER 2026 🏆 Gold buy - 65+Pips") is None,
       "7: James performance brag taken as a call")
    ok(ct.exit_post("خروج الان انعكاس 20 بيب"), "7: source 'exit now' not detected")
    # 6. arrows
    import gold_alerts as ga
    if hasattr(ga, "arrow"):
        ok("🟢" in ga.arrow(1) and "🔴" in ga.arrow(-1), "6: rise must be 🟢▲, fall 🔴▼")
    return fails


if __name__ == "__main__":
    f = check()
    print("selfcheck:", "ALL PASS" if not f else "FAILED:\n  " + "\n  ".join(f))
    sys.exit(1 if f else 0)

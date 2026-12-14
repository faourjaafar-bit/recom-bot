"""JAVA FINAL VERDICT channel (user, 2026-12-13: a new Telegram channel "JaVaGoldtrading" that gets ONLY the single
clean final call, no source names, no filter talk, no analysis chatter — "give the final verdict recom and best, no
much talkings, just calls simple ... all in english and professional calls", Arabic line then English line).

It runs ALONGSIDE java_recomm (user's choice, 2026-12-13): java_recomm keeps the full source cards + 7/7 breakdown +
candle read; this channel gets the stripped verdict only. A call reaches here only after it has already passed the
4/7 JAVA filter (desk agrees, no opposite, fresh) in channel_track.relay() or the @@ desk call in recom_now — so the
"priority + desk agree" rule the user chose is already enforced upstream; this module just prints the clean card.

Target channel id comes from env JAVAGOLD_VERDICT_ID (the posting bot must be an admin of JaVaGoldtrading). If it is
not set, post() is a no-op and logs once, so the code ships safe and goes live the moment the id is added.
"""
import os

import gold_alerts as ga
import recom
import recom_track

HERE = os.path.dirname(os.path.abspath(__file__))


def channel():
    """The JaVaGoldtrading chat id, or None when it has not been configured yet."""
    return ga.load_env(ga.ENV_PATH).get("JAVAGOLD_VERDICT_ID")


def _exit_lines(rule, quick):
    """One clean pair of lines (Arabic, then English) for how to manage the trade — no filter/source talk."""
    if quick:
        return (f"\n💰 +${quick:g}: أغلق الصفقة كاملة"
                f"\n💰 +${quick:g}: close the whole trade")
    if rule == "tp1":
        return ("\n💰 عند TP¹: أغلق الصفقة كاملة"
                "\n💰 At TP¹: close the whole trade")
    if rule == "tp12":
        return ("\n💰 عند TP¹: أغلق النصف والوقف إلى الدخول · عند TP²: أغلق الباقي"
                "\n💰 At TP¹: close half, stop to entry · At TP²: close the rest")
    # default = claim (bank each target, stop to entry after TP1)
    return ("\n💰 خذ الربح عند كل هدف، والوقف إلى الدخول بعد TP¹"
            "\n💰 Bank each target, move stop to entry after TP¹")


def order_type(plan):
    """(TYPE, wait-line) from live spot vs entry, so a LIMIT/STOP is obvious and never read as a market entry
    (user, 2026-12-13: "fix the call when its call limit buy or sell limit, it should be obvious for reader with a
    sign"). SELL LIMIT = wait for price to RISE to entry; SELL STOP = breakout below; BUY LIMIT = wait for price to
    DROP; BUY STOP = breakout above. Same rule as tradfi_alert.order_type."""
    try:
        import live
        px = (live.quote("OANDA:XAUUSD") or {}).get("close")
    except Exception:  # noqa: BLE001
        px = None
    e, sell = plan["entry"], plan["side"] == "sell"
    if px is None or abs(px - e) <= 0.8:
        return (("SELL NOW" if sell else "BUY NOW"), "⚡ سوق الآن — ادخل فوراً · market now, enter immediately")
    if sell and e > px:
        return ("SELL LIMIT", f"⏳ معلّق — انتظر صعود السعر إلى {e:.1f} (السعر الآن {px:.1f}) · pending LIMIT, wait for price to rise to {e:.1f} (now {px:.1f})")
    if sell:
        return ("SELL STOP", f"⛔ معلّق — بيع عند كسر {e:.1f} للأسفل (السعر الآن {px:.1f}) · pending STOP, sell on break below {e:.1f} (now {px:.1f})")
    if e < px:
        return ("BUY LIMIT", f"⏳ معلّق — انتظر نزول السعر إلى {e:.1f} (السعر الآن {px:.1f}) · pending LIMIT, wait for price to drop to {e:.1f} (now {px:.1f})")
    return ("BUY STOP", f"⛔ معلّق — شراء عند كسر {e:.1f} للأعلى (السعر الآن {px:.1f}) · pending STOP, buy on break above {e:.1f} (now {px:.1f})")


def clean_text(plan, rule="claim", quick=None):
    """Ultra-minimal, ENGLISH-ONLY, numbers-first verdict card (user, 2026-12-13: "i dont want arabic any more, i want
    limited writings, only numbers"). Just: direction + order type (NOW/LIMIT/STOP) + entry, three targets, stop.
    No Arabic, no prose, no management paragraph, no entry-window sentence."""
    f = lambda v: f"{v:.1f}"
    sell = plan["side"] == "sell"
    arrow = "🔴▼" if sell else "🟢▲"
    otype, _ = order_type(plan)
    sign = "⏳" if "LIMIT" in otype else ("⛔" if "STOP" in otype else "⚡")
    head = f"🥇 {sign} {otype} {arrow}  {f(plan['entry'])}"
    return (f"{head}\n"
            f"🎯 {f(plan['t1'])} · {f(plan['t2'])} · {f(plan['t3'])}\n"
            f"🛑 {f(plan['stop'])}")


def update(vmsg, text):
    """Post a minimal follow-up (TP hit / SL / shift close) as a reply under the verdict card. No-op if the channel
    or the card id is missing. Never raises — a verdict-channel problem must not break the main follow-up."""
    chan = channel()
    if not chan or not vmsg:
        return
    try:
        recom_track.post(chan, text, reply=vmsg)
    except Exception as e:  # noqa: BLE001
        ga.log(f"verdict update failed: {e}")


def post(plan, rule="claim", quick=None, tag="VERDICT"):
    """Post the clean verdict to JaVaGoldtrading. Returns the message id, or None (no channel / failure). Never raises —
    the caller's main relay must not break if the verdict channel is down."""
    chan = channel()
    if not chan:
        ga.log("verdict: JAVAGOLD_VERDICT_ID not set, skipping the final-verdict post (channel not configured yet)")
        return None
    try:
        path = os.path.join(recom.OUT, "VERDICT.png")
        h1 = []
        try:
            import zone_plan as zp
            from datetime import datetime, timezone
            for x in zp.yahoo_bars("GC=F", "1mo", "60m"):
                x["lab"] = datetime.fromtimestamp(x["ts"], timezone.utc).strftime("%d %H:%M")
                h1.append(x)
        except Exception as e:
            ga.log(f"verdict chart bars failed: {e}")
        if h1:
            recom.chart(h1, plan, "GOLD (XAUUSD) · JAVA FINAL VERDICT", path, 40)
            return recom.send_photo(chan, path, clean_text(plan, rule, quick))
        # no chart data: still send the text so the call is never lost (recom_track.post = sendMessage)
        recom_track.post(chan, clean_text(plan, rule, quick))
        return True
    except Exception as e:
        ga.log(f"verdict post failed: {e}")
        return None


if __name__ == "__main__":
    demo = {"side": "buy", "entry": 3840.0, "stop": 3832.0, "t1": 3846.0, "t2": 3852.0, "t3": 3860.0}
    print("channel:", channel() or "(JAVAGOLD_VERDICT_ID not set)")
    print(clean_text(demo, "claim"))

"""Bybit executor: trades every java_recomm call on YOUR Bybit account (USDT perpetuals), inside the limits in
tools/trading-safety/risk_limits.json. DEMO by default (Bybit demo trading, fake money). Live only when YOU switch
it on (see below).

  python3 bybit_exec.py check    # account, limits, proof gate, what it would do now (no orders)
  python3 bybit_exec.py run      # place / close orders (called every minute by recom_track.py watch)

Markets: gold -> XAUUSDT, oil -> CLUSDT, NVDA -> NVDAUSDT (Bybit linear perpetuals).
Each call becomes ONE limit order with its stop-loss and take-profit attached, at the same % distance as the
call (the take-profit is the call's win level: TP1 for the 78% bots, TP3 for the oil scalp bot).
Size: risk max_loss_per_trade_pct of equity, never a position above max_position_pct_of_equity, rounded down to
the contract step. Guards: KILL_SWITCH file, max_daily_loss_pct (vs equity at the first run of the UTC day),
max_open_positions, calls under 10 minutes old. A call that ends another way is closed with a reduce-only limit.

LIVE (your money) is OFF unless ALL are true, and Claude never does any of them for you:
  1. "bybit_mode": "live" in risk_limits.json, set by you,
  2. BYBIT_LIVE_KEY / BYBIT_LIVE_SECRET in tools/trading-safety/.env, put there by you
     (make the key trade-only: no withdrawals, IP-restricted),
  3. the forward test has proved the bot for that market (alpaca_exec.proved),
  4. While "require_human_approval_per_order" is true (the user's choice, 2026-12-03), every live order is sent to
     your Telegram with ✅ Place / ❌ Skip buttons and is only placed after ✅ (10 min to answer, price re-checked at
     that moment). Set it false only to let the bot trade alone, and then the forward-test proof gate applies.
Every trade follows the card: TP1 close 25% + stop to entry, TP2 close half the rest + stop to TP1, TP3 on the order.
Demo keys go in BYBIT_DEMO_KEY / BYBIT_DEMO_SECRET (created in Bybit -> Demo Trading -> API).
"""
import hashlib
import hmac
import json
import math
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

import alpaca_exec as ax
import gold_alerts as ga
import recom_track

HERE = os.path.dirname(os.path.abspath(__file__))
MARKET = {"GC=F": "XAUUSDT", "CL=F": "CLUSDT", "NVDA": "NVDAUSDT"}
# GOLD ONLY (user, 2026-12-02): no NEW oil / NVDA orders; an open one is still managed
PAUSED = {"CL=F", "NVDA"}
DEMO_URL, LIVE_URL = "https://api-demo.bybit.com", "https://api.bybit.com"


class Bybit:
    def __init__(self, live):
        e = ga.load_env(ga.ENV_PATH)
        key, sec = (e.get("BYBIT_LIVE_KEY"), e.get("BYBIT_LIVE_SECRET")) if live else \
                   (e.get("BYBIT_DEMO_KEY"), e.get("BYBIT_DEMO_SECRET"))
        if not key or not sec:
            raise SystemExit(f"no Bybit {'LIVE' if live else 'demo'} keys in tools/trading-safety/.env")
        self.base, self.key, self.sec, self.live = (LIVE_URL if live else DEMO_URL), key, sec, live

    def _req(self, method, path, params=None):
        ts, rw = str(int(time.time() * 1000)), "5000"
        if method == "GET":
            q = urllib.parse.urlencode(params or {})
            payload, url, data = q, self.base + path + ("?" + q if q else ""), None
        else:
            payload = json.dumps(params or {}, separators=(",", ":"))
            url, data = self.base + path, payload.encode()
        sign = hmac.new(self.sec.encode(), (ts + self.key + rw + payload).encode(), hashlib.sha256).hexdigest()
        h = {"X-BAPI-API-KEY": self.key, "X-BAPI-TIMESTAMP": ts, "X-BAPI-SIGN": sign, "X-BAPI-RECV-WINDOW": rw,
             "Content-Type": "application/json"}
        try:
            r = json.loads(urllib.request.urlopen(urllib.request.Request(url, data=data, headers=h, method=method),
                                                  timeout=20).read())
        except urllib.error.HTTPError as err:
            return {"retCode": err.code, "retMsg": err.read()[:200].decode(errors="ignore")}
        return r

    def equity(self):
        r = self._req("GET", "/v5/account/wallet-balance", {"accountType": "UNIFIED"})
        lst = (r.get("result") or {}).get("list") or []
        if not lst:
            return None, r
        if self.live:
            return float(lst[0]["totalEquity"]), r
        # Demo holds ~170k of Bybit's free BTC/ETH/USDC: count USDT only (our perps settle in it), so coin swings
        # neither size the trades nor trip the daily loss limit
        usdt = [c for c in lst[0].get("coin", []) if c["coin"] == "USDT"]
        return (float(usdt[0].get("equity") or 0) if usdt else 0.0), r

    def positions(self):
        r = self._req("GET", "/v5/position/list", {"category": "linear", "settleCoin": "USDT"})
        return {p["symbol"]: p for p in (r.get("result") or {}).get("list", []) if float(p.get("size") or 0) > 0}

    def order(self, body):
        return self._req("POST", "/v5/order/create", dict(body, category="linear"))


def public(path, params):
    q = urllib.parse.urlencode(params)
    return json.loads(urllib.request.urlopen(f"{LIVE_URL}{path}?{q}", timeout=20).read())["result"]["list"]


def spec(sym):
    i = public("/v5/market/instruments-info", {"category": "linear", "symbol": sym})[0]
    return float(i["lotSizeFilter"]["qtyStep"]), float(i["lotSizeFilter"]["minOrderQty"]), float(i["priceFilter"]["tickSize"])


def last_price(sym):
    return float(public("/v5/market/tickers", {"category": "linear", "symbol": sym})[0]["lastPrice"])


def rnd(v, step):
    return round(math.floor(v / step + 1e-9) * step, 10)


def rpx(v, tick):
    return f"{round(round(v / tick) * tick, 10):.{max(0, -int(math.floor(math.log10(tick))))}f}"


TERMS = os.path.join(HERE, "cache", "bybit_terms.json")


def probe_terms():
    """Hourly (from recom_track watch) until all three work: a smallest-size demo order far from the price (it can
    not fill) with TP/SL, cancelled at once. It tells you on Telegram the moment Bybit accepts a contract."""
    st = recom_track.load(TERMS, {})
    if all(st.get(m) == "ok" for m in MARKET.values()) or time.time() - st.get("_t", 0) < 3600:
        return st
    st["_t"] = time.time()
    try:
        api = Bybit(False)
    except SystemExit:
        return st
    for sym in MARKET.values():
        if st.get(sym) == "ok":
            continue
        step, minq, tick = spec(sym)
        lp = last_price(sym) * 0.9
        qty = max(minq, math.ceil(6 / lp / step) * step)  # Bybit's 5 USDT minimum order value
        r = api.order({"symbol": sym, "side": "Buy", "orderType": "Limit", "qty": f"{round(qty, 8)}", "positionIdx": 0,
                       "price": rpx(lp, tick), "timeInForce": "GTC", "takeProfit": rpx(lp * 1.004, tick),
                       "stopLoss": rpx(lp * 0.988, tick), "tpslMode": "Full"})
        oid = (r.get("result") or {}).get("orderId")
        if oid:
            api._req("POST", "/v5/order/cancel", {"category": "linear", "symbol": sym, "orderId": oid})
            st[sym] = "ok"
            ax.notify_owner(f"✅ Bybit demo now accepts {sym}: the JAVA tool will trade its calls automatically.")
        else:
            st[sym] = r.get("retMsg") or "blocked"
    json.dump(st, open(TERMS, "w"), indent=1)
    return st


APPROVALS = os.path.join(HERE, "cache", "bybit_approvals.json")  # the cloud writes it from your ✅ / ❌ taps (exec_control)
ASK_MINUTES = 10  # an order you have not approved within 10 minutes is dropped
PARTS = (0.25, 0.375, 0.375)  # the card's rule: TP1 close 25% + stop to entry, TP2 close half the rest + stop to TP1


def tg_owner(text, buttons=None, edit=None):
    """Message the owner (Arabic line, then English line); buttons = [(label, callback_data)]. Returns the message id."""
    import bilingual
    e = ga.load_env(ga.ENV_PATH)
    f = {"chat_id": e["TELEGRAM_CHAT_ID"], "text": bilingual.split(text)}
    if buttons:
        f["reply_markup"] = json.dumps({"inline_keyboard": [[{"text": a, "callback_data": b} for a, b in buttons]]})
    if edit:
        f["message_id"] = edit
    try:
        r = json.loads(urllib.request.urlopen(f"https://api.telegram.org/bot{e['TELEGRAM_BOT_TOKEN']}/"
                                              f"{'editMessageText' if edit else 'sendMessage'}",
                                              urllib.parse.urlencode(f).encode(), timeout=20).read())
        return (r.get("result") or {}).get("message_id")
    except Exception as ex:
        ga.log(f"bybit tg failed: {ex}")


def build(t, eq, lim, account_live, pos):
    """(order body, levels, qty, risk $) for a call at TODAY's price, or (None, why). The call's levels are moved by the
    gap between Bybit's price and spot gold, so the stop and targets stay the same distance as on the card."""
    import live
    sym = MARKET[t["sym"]]
    if sym in pos:
        return None, "position already open"
    if len(pos) >= lim["max_open_positions"]:
        return None, "max open positions reached"
    d = 1 if t["side"] == "buy" else -1
    spot = (live.quote("OANDA:XAUUSD") or {}).get("close") if t["sym"] == "GC=F" else None
    px = last_price(sym)
    ref = spot or px
    risk_call = abs(t["entry"] - t["stop"])
    if (ref - t["stop"]) * d <= 0:
        return None, f"price {ref:.1f} already past the stop"
    if (ref - t["t1"]) * d >= 0:
        return None, f"price {ref:.1f} already at TP1"
    if (ref - t["entry"]) * d > 0.3 * risk_call:
        return None, f"price {ref:.1f} ran {abs(ref - t['entry']):.1f} past the entry (chasing)"
    gap = px - ref
    lv = {k: t[k] + gap for k in ("stop", "t1", "t2", "t3")}
    step, minq, tick = spec(sym)
    by_risk = eq * lim["max_loss_per_trade_pct_of_equity"] / 100 / abs(px - lv["stop"]) * min(t.get("size", 1.0), 1.0)
    cap = lim["max_position_pct_of_equity"] if account_live else \
        lim.get("demo_max_position_pct_of_equity", lim["max_position_pct_of_equity"])
    qty = rnd(min(by_risk, eq * cap / 100 / px), step)
    fixed = (lim.get("live_fixed_qty" if account_live else "demo_fixed_qty") or {}).get(sym)
    if fixed:  # the user's own size per trade (2026-12-04: "0.02 is a must" = 0.02 XAUUSDT, live and demo, ~$75 of gold)
        qty = rnd(float(fixed), step)
        if qty * px > 1.0 * eq:
            return None, f"fixed size {qty} is ${qty * px:,.0f}, over the ${eq:,.0f} account"
    if qty < minq:
        return None, f"size {qty} below Bybit's minimum {minq} (account too small for this stop)"
    side = "Buy" if d > 0 else "Sell"
    body = {"symbol": sym, "side": side, "orderType": "Limit", "qty": f"{qty}", "positionIdx": 0,
            "price": rpx(px * (1.0005 if d > 0 else 0.9995), tick), "timeInForce": "GTC",
            "takeProfit": rpx(lv["t3"], tick), "stopLoss": rpx(lv["stop"], tick), "tpslMode": "Full"}
    return (body, lv, qty, round(qty * abs(px - lv["stop"]), 2)), None


def place_order(api, tag, key, built, state):
    body, lv, qty, risk = built
    r = api.order(body)
    ok = r.get("retCode") == 0
    line = f"{body['side']} {qty} {body['symbol']} @{body['price']} SL {body['stopLoss']} TP3 {body['takeProfit']}"
    state[key] = dict(state.get(key, {}), status="open" if ok else "failed", symbol=body["symbol"], qty=qty, qty0=qty,
                      order=body, lv=lv, side=body["side"], passed=0, opened=time.time(),
                      error=None if ok else r.get("retMsg"))
    ga.log(f"bybit {tag} {line} ({key}) ok={ok} {'' if ok else r.get('retMsg')}")
    ax.notify_owner(f"{'✅' if ok else '⚠️'} Bybit {tag} order {'placed' if ok else 'FAILED: ' + str(r.get('retMsg'))}: "
                    f"{line} · risk ${risk} ({key})")
    return ok


def claim(api, tag, key, st, p):
    """Follow the card on Bybit: TP1 -> close 25% and stop to entry; TP2 -> close half the rest and stop to TP1.
    TP3 is the take-profit already on the order."""
    sym, d = st["symbol"], (1 if st["side"] == "Buy" else -1)
    px = last_price(sym)
    step, _, tick = spec(sym)
    for n in (1, 2):
        if st.get("passed", 0) >= n or (px - st["lv"][f"t{n}"]) * d < 0:
            continue
        size = float(p["size"])
        part = min(size, rnd(st["qty0"] * PARTS[n - 1], step))
        if part > 0 and part < size:
            api.order({"symbol": sym, "side": "Sell" if d > 0 else "Buy", "orderType": "Limit", "qty": f"{part}",
                       "price": rpx(px * (0.998 if d > 0 else 1.002), tick), "timeInForce": "IOC",
                       "reduceOnly": True, "positionIdx": 0})
        new_sl = float(p.get("avgPrice") or st["lv"]["stop"]) if n == 1 else st["lv"]["t1"]
        r = api._req("POST", "/v5/position/trading-stop", {"category": "linear", "symbol": sym, "positionIdx": 0,
                                                           "tpslMode": "Full", "stopLoss": rpx(new_sl, tick)})
        st["passed"] = n
        ax.notify_owner(f"💰 Bybit {tag} {sym}: TP{n} reached at {px} · closed {part} · stop moved to {rpx(new_sl, tick)}"
                        f"{'' if r.get('retCode') == 0 else ' (stop move FAILED: ' + str(r.get('retMsg')) + ')'} ({key})")


def run(place=True):
    lim = ax.limits()
    live_mode = lim.get("bybit_mode") == "live"
    if os.path.exists(os.path.join(ax.SAFE, lim.get("kill_switch_file", "KILL_SWITCH"))):
        return {"stopped": "KILL_SWITCH file present: no new orders"}
    report = {"mode": "LIVE" if live_mode else "demo", "actions": []}
    calls = recom_track.load(recom_track.OPEN, {})
    approvals = recom_track.load(APPROVALS, {})
    for account_live in ([False, True] if live_mode else [False]):
        try:
            api = Bybit(account_live)
        except SystemExit as ex:
            report["actions"].append(str(ex))
            continue
        tag = "LIVE" if account_live else "demo"
        sfile = os.path.join(HERE, "cache", f"bybit_exec_{tag.lower()}.json")
        state = recom_track.load(sfile, {})
        eq, raw = api.equity()
        if eq is None:
            report["actions"].append(f"{tag}: Bybit error {raw.get('retCode')} {raw.get('retMsg')}")
            continue
        if eq <= 0:
            report["actions"].append(f"{tag}: the account has no funds")
            continue
        if not account_live:  # the demo mirrors the real account size (config.json "account"), plus what it has made
            state.setdefault("_base_usdt", eq)
            eq = json.load(open(os.path.join(HERE, "config.json"))).get("account", 400) + eq - state["_base_usdt"]
        day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        if state.get("_day") != day or not state.get("_day_start"):
            state["_day"], state["_day_start"] = day, eq
        pos = api.positions()
        report[tag.lower()] = {"equity": eq, "day_pnl": round(eq - state["_day_start"], 2), "positions":
                               [(s, p["side"], p["size"], p.get("unrealisedPnl")) for s, p in pos.items()]}
        for key, st in list(state.items()):
            if key.startswith("_") or not isinstance(st, dict):
                continue
            sym = st.get("symbol")
            # 1) open trades: closed by Bybit (stop / TP3), call ended in the channel, or a TP step to follow
            if st.get("status") == "open":
                if sym not in pos:
                    if time.time() - st.get("opened", 0) > 120 and place:
                        api._req("POST", "/v5/order/cancel-all", {"category": "linear", "symbol": sym})
                        st["status"] = "closed"
                        ax.notify_owner(f"🏁 Bybit {tag} {sym}: position closed (stop, TP3 or an unfilled order cancelled) ({key})")
                    continue
                if key not in calls and place:
                    p = pos[sym]
                    _, _, tick = spec(sym)
                    px = last_price(sym)
                    close_side = "Sell" if p["side"] == "Buy" else "Buy"
                    api.order({"symbol": sym, "side": close_side, "orderType": "Limit", "qty": p["size"],
                               "price": rpx(px * (0.998 if close_side == "Sell" else 1.002), tick),
                               "timeInForce": "IOC", "reduceOnly": True, "positionIdx": 0})
                    st["status"] = "closed"
                    report["actions"].append(f"{tag}: closed {sym} (call ended)")
                    ax.notify_owner(f"↩️ Bybit {tag}: closed {sym} at ~{px}, its java_recomm call ended ({key})")
                    continue
                if st.get("lv") and place:
                    claim(api, tag, key, st, pos[sym])
            # 2) waiting for your tap
            elif st.get("status") == "awaiting":
                a = approvals.get(key)
                gone = key not in calls
                if a and not a.get("ok"):
                    st["status"] = "declined"
                elif a and a.get("ok") and not gone:
                    built, why = build(calls[key], eq, lim, account_live, pos)
                    if why:
                        st["status"], st["why"] = "skipped", why
                        tg_owner(f"⛔ لم يُنفَّذ: {why}\n⛔ NOT placed after your OK: {why} ({key})")
                    elif place:
                        place_order(api, tag, key, built, state)
                        pos = api.positions()
                elif gone or time.time() - st["asked"] > ASK_MINUTES * 60:
                    st["status"] = "expired"
                    if st.get("msg"):
                        tg_owner(f"⌛ انتهت المهلة، لم يُنفَّذ\n⌛ Expired, NOT placed ({key})", edit=st["msg"])
        # 3) NEW calls
        day_lim = lim["max_daily_loss_pct_of_equity"] if account_live else \
            lim.get("demo_max_daily_loss_pct_of_equity", lim["max_daily_loss_pct_of_equity"])  # demo 10% (user, 2026-12-03)
        stopped = eq - state["_day_start"] <= -day_lim / 100 * state["_day_start"]
        if stopped:
            report["actions"].append(f"{tag}: daily loss limit hit, only 6/7+ agent calls today" if not account_live
                                     else f"{tag}: daily loss limit hit, no new orders today")
        if not stopped or not account_live:
            for key, t in calls.items():
                if key in state or t["sym"] not in MARKET or t["sym"] in PAUSED:
                    continue
                # BOUNCE BACK (user, 2026-12-03: "no limits stopping us from bouncing back ... 6/7 agent calls"): on the
                # DEMO a call that passed 6+ of the 7 agent checks still trades after the daily stop, at the normal 1%
                # size (never sized up to win the loss back). LIVE keeps the daily stop for every call.
                if stopped and (t.get("score") or 0) < 6:
                    continue
                if t.get("status") == "pending":
                    continue  # a limit call the price has not reached yet: traded when the channel marks it filled
                if time.time() - (t.get("filled") or t["posted"]) > 600:
                    state[key] = {"status": "skipped", "why": "call older than 10 minutes"}
                    continue
                ask = account_live and lim.get("require_human_approval_per_order", True)
                if account_live and not ask:
                    ok, why = ax.proved(t["sym"])  # no human in the loop: the forward-test proof is the gate
                    if not ok:
                        state[key] = {"status": "skipped", "why": why}
                        continue
                built, why = build(t, eq, lim, account_live, pos)
                if why in ("position already open", "max open positions reached") and not account_live:
                    continue  # demo: retry next minute (the old trade may close on a flip) until the 10-min window ends (2026-12-03)
                if why:
                    state[key] = {"status": "skipped", "why": why}
                    continue
                body, lv, qty, risk = built
                line = f"{body['side']} {qty} {body['symbol']} @{body['price']} SL {body['stopLoss']} TP3 {body['takeProfit']}"
                if ask:  # YOU decide each live order (user, 2026-12-03: "Robot asks per order")
                    if place:
                        f1 = rpx(lv["t1"], 0.01)
                        msg = tg_owner(
                            f"🔔 أمر حقيقي على Bybit ينتظر موافقتك ({ASK_MINUTES} دقائق)\n"
                            f"🔔 LIVE Bybit order waiting for YOUR OK ({ASK_MINUTES} min)\n\n"
                            f"{'🟢 BUY' if body['side'] == 'Buy' else '🔴 SELL'} {qty} {body['symbol']} @{body['price']}\n"
                            f"SL {body['stopLoss']} · TP1 {f1} · TP3 {body['takeProfit']}\n"
                            f"المخاطرة ${risk} من رصيد ${eq:,.0f}\nRisk ${risk} of ${eq:,.0f} equity\n"
                            f"Call: {key} · {ax.proved(t['sym'])[1]}",
                            buttons=[("✅ نفّذ Place", f"ok|{key}"), ("❌ تخطَّ Skip", f"no|{key}")])
                        state[key] = {"status": "awaiting", "symbol": body["symbol"], "asked": time.time(), "msg": msg}
                    report["actions"].append(f"{tag}: asked you: {line}")
                    continue
                if place:
                    place_order(api, tag, key, built, state)
                    pos = api.positions()
                report["actions"].append(f"{tag}: {'PLACED' if place else 'would place'} {line}")
        if place:
            json.dump(state, open(sfile, "w"), indent=1)
    return report


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "check"
    lim = ax.limits()
    print("bybit mode:", lim.get("bybit_mode", "demo"), "| approval per live order:", lim.get("require_human_approval_per_order"))
    for s, m in MARKET.items():
        print(f"{m}: last {last_price(m)} | proof gate: {ax.proved(s)[1]}")
    print(run(place=mode == "run"))

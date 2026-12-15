"""Cloud runner (GitHub Actions): the same recom bots, running while the Mac is off.

One workflow run lasts about 50 minutes and starts the next run itself just before it ends (workflow_dispatch), so the
bot runs around the clock. GitHub's "every 5 min" cron only fires about once an hour (2026-11-25: the close summary
and the next plan were missed), so the cron is only the backup that restarts the chain.
  - every 5 min:   @@ (recom_now.py send: gold + oil calls) and the 5-min candle engine (live_recom.py run),
                   and chart_read.py (the 30-min candle & level read, posted once per closed 30-min candle)
                   and reader.py run (7-check reader, owner-only paper test, 2026-11-30..12-25)
  - every minute:  recom_track.watch(): fills, TP / SL replies, price replies, and market_events (the closes,
                   the close summary and the next session plan)
State (open calls, message ids, history) lives in ../../state/*.json, copied into cache/ before each step
and committed back after, so no call is lost or posted twice between runs.
"""
import json
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
STATE = os.path.join(ROOT, "state")
CACHE = os.path.join(HERE, "cache")
FILES = ("verdict_day.json", "recom_open.json", "recom_history.json", "live_recom.json", "forward.json", "desk_log.jsonl",
         "desk_weights.json", "desk_last.json", "exec_control_offset.json", "bybit_approvals.json", "bybit_exec_demo.json", "bybit_terms.json",
         "market_events.json", "hunter_seen.json",  # the alerts already sent, so a close is never posted twice
         # trusted-channel trials + backtest table (checked every minute by recom_track watch, 2026-11-25)
         "channels/trial_mmsignalsfx.json", "channels/trial_xauusd_signals.json", "channels/table.json",
         "channels/trial_mahmoudgoldfx.json", "channels/trial_gold_vip_signanlas.json", "channels/trial_jamesgoldmaster.json", "channels/trial_startrading_academy48.json", "patch_said.json",
         "nyopen_paper.json", "paper_rules.json", "sweep_paper.json",
         "chart_read.json", "level_odds_table.json", "reader_paper.json", "zone4h.json", "lead_paper.json")  # 30-min chart read to java_recomm (2026-11-29)  # NY-open rule paper test, owner only (2026-11-27)  # the priority channel (2026-11-26)
# The phone's /kill creates this file; it lives in state/ so it survives between runs (a /kill sent while the Mac is off still holds).
SAFE = os.path.join(ROOT, "tools", "trading-safety")
KILL = "KILL_SWITCH"
RUN_SECONDS = int(os.environ.get("RUN_SECONDS", "3000"))


def pull():
    os.makedirs(CACHE, exist_ok=True)
    for f in FILES:
        if os.path.exists(os.path.join(STATE, f)):
            os.makedirs(os.path.dirname(os.path.join(CACHE, f)), exist_ok=True)
            shutil.copy(os.path.join(STATE, f), os.path.join(CACHE, f))
    close_req()
    os.makedirs(SAFE, exist_ok=True)
    if os.path.exists(os.path.join(STATE, KILL)):
        shutil.copy(os.path.join(STATE, KILL), os.path.join(SAFE, KILL))
    elif os.path.exists(os.path.join(SAFE, KILL)):
        os.remove(os.path.join(SAFE, KILL))


def close_req():
    """state/close_req.json = calls the owner closed by hand from the Mac ({"close": {key: r}}, already announced in
    java_recomm). Drop them from the open calls and book them in the history, once (user, 2026-11-30: "close deals as
    both were meant on same sell chart, fix it in total winning")."""
    req = os.path.join(STATE, "close_req.json")
    if not os.path.exists(req):
        return
    try:
        q = json.load(open(req))
        op_f, h_f = os.path.join(CACHE, "recom_open.json"), os.path.join(CACHE, "recom_history.json")
        op = json.load(open(op_f)) if os.path.exists(op_f) else {}
        h = json.load(open(h_f)) if os.path.exists(h_f) else []
        for k, r in q.get("close", {}).items():
            t = op.pop(k, None)
            if t is not None:
                h.append({"key": k, "status": "closed", "r": r, "closed": q.get("ts", time.time()), "exit": q.get("px"),
                          **{x: t.get(x) for x in ("sym", "side", "entry", "stop", "t1", "t2", "t3", "posted")}})
                print("closed by owner:", k, r)
        json.dump(op, open(op_f, "w"), indent=1)
        json.dump(h, open(h_f, "w"), indent=1)
    except Exception as e:
        print("close_req failed:", e)
    os.remove(req)  # git add state stages the removal on the next push


def push():
    changed = False
    for f in FILES:
        src = os.path.join(CACHE, f)
        if os.path.exists(src):
            old = open(os.path.join(STATE, f), "rb").read() if os.path.exists(os.path.join(STATE, f)) else None
            if old != open(src, "rb").read():
                os.makedirs(os.path.dirname(os.path.join(STATE, f)), exist_ok=True)
                shutil.copy(src, os.path.join(STATE, f))
                changed = True
    live_kill, kept_kill = os.path.join(SAFE, KILL), os.path.join(STATE, KILL)
    if os.path.exists(live_kill) != os.path.exists(kept_kill):
        shutil.copy(live_kill, kept_kill) if os.path.exists(live_kill) else os.remove(kept_kill)
        changed = True
    if changed and os.environ.get("CI"):
        run = lambda *a: subprocess.run(a, cwd=ROOT, check=False, capture_output=True)
        run("git", "add", "state")
        run("git", "-c", "user.name=recom-bot", "-c", "user.email=bot@users.noreply.github.com",
            "commit", "-m", "state")
        for _ in range(3):
            if run("git", "pull", "--rebase", "--autostash", "-X", "theirs").returncode == 0 and run("git", "push").returncode == 0:
                break
            time.sleep(2)


def step(*args):
    r = subprocess.run([sys.executable, *args], cwd=HERE, capture_output=True, text=True, timeout=240)
    print((r.stdout + r.stderr)[-600:])


def next_run():
    """Queue the next run (it starts when this one ends: the workflow's concurrency group keeps one at a time)."""
    if os.environ.get("CI") and os.environ.get("GH_TOKEN"):
        r = subprocess.run(["gh", "workflow", "run", "recom.yml", "-R", os.environ.get("GITHUB_REPOSITORY", "")],
                           capture_output=True, text=True)
        print("next run queued" if r.returncode == 0 else "next run not queued: " + r.stderr[-300:])


def channels():
    """New Telegram channel calls -> JAVA filter -> java_recomm. Run between the slow 5-minute steps too, so a source call
    waits about a minute, not until all of them finish (user, 2026-12-03: "you ordered so late the last call of selling,
    be faster")."""
    step("channel_track.py")
    push()


def main():
    t0 = time.time()
    pull()
    n, candle = 0, None
    while time.time() - t0 < RUN_SECONDS:
        if int(time.time() // 300) != candle:  # CALLS FIRST, within a minute of each 5-min candle close (user, 2026-12-03:
            # "take yourself faster in plans, 1 minute"). They used to run on a 5-min timer counted from the job start,
            # up to ~5 min after the close, and JAVA's call ran last, behind the slow paper tests.
            candle = int(time.time() // 300)
            step("recom_now.py", "send")
            push()  # a new call reaches the Mac's demo robot at once, not after the slower steps below (2026-11-30)
            step("lead_paper.py", "run")  # JAVA's own candle-read calls (GOLDJAVA) to java_recomm
            push()
            step("live_recom.py", "run")
            push()
            step("sweep_paper.py", "run")  # deep liquidity-sweep entry: owner-only paper test, 30 trades or 2027-01-29 (2026-12-12)
            channels()
        if n % 5 == 0:
            step("nyopen_paper.py", "run")
            step("paper_rules.py", "run")  # VWAP (oil) + VALUE (gold, oil) paper test, owner only
            channels()
            step("chart_read.py", "send")  # 30-min candle & level read to java_recomm, once per closed candle
            step("reader.py", "run")  # 7-check reader: owner-only paper test to 12-25
            channels()
            step("zone4h.py", "send")  # my own Akl-style 4H plan to java_trading, only when the plan changes (2026-12-02)
            push()
        n += 1
        time.sleep(max(0, min(60 - (time.time() - t0) % 60, 300 - time.time() % 300 + 5)))  # wake 5 s after a 5-min close
        step("recom_track.py", "watch")
        push()
    next_run()


if __name__ == "__main__":
    main()

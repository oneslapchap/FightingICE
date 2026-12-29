#!/bin/bash
# Companion for FightArena Live v2.1, for an existing single-round synchronized cup.
# No arguments = read-only status. --resume [name] = play the remaining matches.
# Does not change the installed source, model settings, billing options or saved logins.
set -euo pipefail
export PATH="$PATH:$HOME/.local/bin:$HOME/.grok/bin"
if [[ ! -x .venv/bin/python || ! -f cup.py || ! -f entrants.py ]]; then
    echo 'Run this from the installed FightArena folder containing cup.sh. Run bash setup.sh first.' >&2
    exit 1
fi
if [[ "$(uname -s)" == Darwin && "$#" -gt 0 && "$1" == "--resume" ]]; then
    export PATH="$(brew --prefix openjdk@21)/bin:$PATH"
fi
exec .venv/bin/python -Bu - "$@" <<'PYTHON'
import argparse, csv, fcntl, inspect, json, re, subprocess, sys, threading, time
from pathlib import Path
import cup
import entrants as E
import broadcast

LIMIT = 600
original_cli = E.cli

def longer_cli(cmd, timeout=300):
    if cmd[:2] != ["claude", "-p"]:
        return original_cli(cmd, timeout)
    done = threading.Event()
    def report():
        t = 0
        while not done.wait(60):
            t += 60
            print(f"Waiting for Claude ({t}s of {LIMIT}s). No extra request sent.", flush=True)
    thread = threading.Thread(target=report, daemon=True)
    thread.start()
    try:
        return original_cli(cmd, LIMIT)
    except RuntimeError as err:
        if isinstance(err.__context__, subprocess.TimeoutExpired) or "claude timed out" in str(err):
            raise RuntimeError(f"No completed Claude response in {LIMIT}s. No automatic retry. Check /usage inside Claude Code and run claude doctor.") from None
        raise
    finally:
        done.set()
        thread.join(timeout=1)

def require(cond, msg):
    if not cond:
        raise RuntimeError(msg)

def load(folder):
    return json.loads((folder/"results.json").read_text(encoding="utf-8"))

def pending():
    out = []
    for p in sorted((cup.ROOT/"cups").glob("*/results.json")):
        folder = p.parent
        if folder.is_symlink() or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,48}", folder.name):
            continue
        try:
            s = load(folder)
            if s["options"]["mode"] != "live":
                continue
            games = s["games"]
            count = sum(bool(g["winner"]) for g in games)
            next_game = next((g for g in games if not g["winner"]), None)
            label = "finished" if not next_game else "next: " + cup.STAGE[next_game["id"]]
            print(f"{folder.name}   {count}/{len(games)} matches saved   {label}")
            if next_game:
                out.append(folder)
        except (KeyError, OSError, TypeError, ValueError):
            print(f"{folder.name}   unreadable checkpoint, left alone")
    return out

def configuration(folder, state, args):
    cfg = state["options"]
    games = state["games"]
    require(cfg["mode"]=="live" and cfg["scoring"]=="single" and not cfg.get("realtime"),
            "This helper needs a synchronized, single-round live tournament.")
    require([g["id"] for g in games] == cup.IDS and not games[-1]["winner"],
            "Expected an unfinished v2.1 bracket.")
    # Check the saved progression before invoking any providers.
    expected = cup.new_games()
    for i, game in enumerate(games):
        require(game["players"] == expected[i]["players"], "Inconsistent saved bracket. Check the original results.json.")
        if game["winner"]:
            require(game["winner"] in game["players"] and all(g["winner"] for g in games[:i]),
                    "Inconsistent winner in saved bracket. Restore the original results.json.")
            expected[i]["winner"] = game["winner"]
            cup.advance(expected)
    argv = ["live", "--name", folder.name, "--interval", str(cfg["refresh_frames"]//60),
            "--characters", *cfg["characters"], "--turns", str(cfg["turns"]), "--intro", str(args.intro)]
    if cfg["preset"] == "max": argv.append("--max")
    if args.no_window: argv.append("--no-window")
    a = cup.arguments(argv)
    a.viewer = True
    require(cup.settings(a)==cfg, "Settings changed. Restore this cup's original models.toml selections.")
    require(set(state["models"])==set(E.NAMES), "Missing saved models.")
    checks = folder/"preflight"/"Models.csv"
    require(checks.is_file(), "Missing the initial five-client test record. Use the original launcher.")
    with checks.open(encoding="utf-8-sig", newline="") as f:
        checked = {r["player"] for r in csv.DictReader(f) if r["stage"]=="test"}
    require(checked==set(E.NAMES.values()), "Incomplete original test record. Use the original launcher.")
    require((cup.ROOT/".build"/"Broadcast.class").is_file() and (cup.arena.GAME/"FightingICE.jar").is_file(),
            "Use your installed v2.1 folder with the game and viewer.")
    return a

def check_clients(state):
    active = {p for g in state["games"] if not g["winner"] for p in g["players"] if p}
    require(active and active.issubset(E.NAMES), "Invalid players in saved bracket.")
    print("Checking remaining clients without requesting test moves. Gameplay uses account allowances.")
    for name in sorted(active):
        current = E.resolve(name, state["options"]["selection"][name])
        require(current==state["models"][name], f"{E.NAMES[name]} selection differs from the original tournament.")
        print(f"  {E.NAMES[name]}   {current.get('id') or 'account default'}   {current.get('effort') or ''}")
        if name == "gemini":
            # Never infer exhaustion from a generic 429 or the word 'credits'.
            try:
                status = E.brains._agy(["usage"])
            except (OSError, RuntimeError, subprocess.SubprocessError):
                status = None
            if status is not None and not status.returncode:
                # Respect an intentionally customized installation. Do not infer the
                # overage setting from the CLI's account-level preferences.
                stock = '"useG1Credits":false' in inspect.getsource(E.brains.gemini_plan)
                output = re.sub(r"\x1b\[[0-9;]*[a-zA-Z]", "", status.stdout)
                for line in output.splitlines():
                    if re.search(r"\bgemini models\b.*\b(?:weekly|5[- ]?hour)\b.*\bremaining\b[\s:│|]*0(?:\.0+)?\s*%", line, re.I):
                        if stock:
                            raise RuntimeError("Antigravity reports 0% remaining for Gemini. Check agy usage for its reset time. No moves requested.")
                        print("  Gemini has no remaining allowance. Your customized launcher may spend credits.")
            else:
                print("  Could not verify Google's quota. Login and model checks alone cannot confirm remaining usage.")
    return active

def finish(folder, state, a):
    models = state["models"]
    cfg = state["options"]
    opts = dict(cfg, models=models)
    games = state["games"]
    cup.initialize_board(folder)
    broadcast.prepare(folder, not a.no_window, playing=True)
    try:
        for game in games:
            if game["winner"]:
                continue
            while not game["winner"]:
                plan = cup.next_round(game, cfg)
                plan["mode"] = "live"
                plan["models_shown"] = [broadcast.requested(models,k) for k in plan["providers"]]
                print("\n" + plan["label"] + "   " + " vs ".join(E.NAMES[k] for k in plan["providers"]))
                summary = cup.play(a, opts, game, plan, folder)
                leg = cup.record(game, summary, plan)
                cup.advance(games)
                cup.save(folder, state)
                cup.show_board(folder, game, leg, "RESULT", leg["hp"])
                broadcast.result(folder, leg, models)
                print("Saved", leg["method"], E.NAMES.get(leg["winner"], "Draw"))
                if game["winner"]:
                    E.atomic(folder/(game["id"]+".html"), (folder/"Bracket.html").read_text())
                elif leg["attempt"] % 3 == 0:
                    print("Three draws. Pausing to protect quota.")
                    broadcast.status(folder, "note", "Three draws   /   Resume in Terminal")
                    return
                if not games[-1]["winner"]:
                    time.sleep(3)
        print("\nCHAMPION  ", E.NAMES[games[-1]["winner"]])
        print("Results  ", folder/"Results.txt")
    except BaseException:
        broadcast.status(folder, "note", "Paused   /   Check Terminal before resuming")
        raise

def main():
    parser = argparse.ArgumentParser(description="List saved live cups. Only --resume starts play.")
    parser.add_argument("--resume", nargs="?", const="", metavar="CUP",
                        help="Play the remaining matches. Without a name, require exactly one unfinished live cup.")
    parser.add_argument("--no-window", action="store_true", help="Use the already open viewer")
    parser.add_argument("--intro", type=broadcast.intro_seconds, default=6,
                        help="Extra matchup card seconds (0 to 60, default 6)")
    args = parser.parse_args()
    unfinished = pending()
    if args.resume is None:
        print("Status only. No CLI calls or game changes.")
        if not unfinished: print("No unfinished live cup here.")
        return
    if args.resume:
        unfinished = [p for p in unfinished if p.name == args.resume]
    require(unfinished, "No matching unfinished live cup. Nothing started.")
    require(len(unfinished)==1, "Several unfinished cups. Add the cup name after --resume.")
    folder = unfinished[0]
    with (folder/".lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("This tournament is already running.") from None
        state = load(folder)
        a = configuration(folder, state, args)
        print(f"Resuming {folder.name}. The unfinished round starts at full HP. Claude move timeout {LIMIT}s.")
        check_clients(state)
        E.cli = longer_cli
        try:
            finish(folder, state, a)
        finally:
            E.cli = original_cli

if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit("\nStopped. Completed rounds remain saved.")
    except (ValueError, KeyError, TypeError, RuntimeError, OSError, EOFError, subprocess.SubprocessError) as err:
        sys.exit(f"Stopped. {err}")
PYTHON

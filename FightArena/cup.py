"""Five live command-line players, four pairings, one champion."""

import argparse
import csv
import fcntl
import io
import json
import re
import secrets
import subprocess
import threading
import time

import arena
import brains
import broadcast
import entrants as E
import model_report

ROOT = arena.ROOT
TEMPLATE = ROOT / "AI-Fight-Cup.html"
IDS = ["P", "S1", "S2", "F"]
LINEUP = [["grok", "perplexity"], ["chatgpt", None], ["gemini", "claude"], [None, None]]


def arguments(argv=None):
    cmd = argparse.ArgumentParser(
        description="Live AI Fight Cup. Five automatic players. No API keys."
    )
    cmd.add_argument("--version", action="version", version="FightArena Live v2.1")
    cmd.add_argument(
        "action",
        nargs="?",
        default="check",
        choices=(
            "watch",
            "board",
            "codex",
            "check",
            "test",
            "live",
            "demo",
            "lineup",
        ),
        help="Open the broadcast (watch), play (live or demo), or inspect client and model settings.",
    )
    cmd.add_argument(
        "--max",
        action="store_true",
        help="Use the max lineup in models.toml. Account limits still apply.",
    )
    step = cmd.add_mutually_exclusive_group()
    step.add_argument(
        "--one",
        action="store_true",
        help="Finish one matchup and save",
    )
    step.add_argument(
        "--one-fight",
        action="store_true",
        help="Stop after one complete fight. Repeat to play the next fight.",
    )
    step.add_argument(
        "--one-round", action="store_true", help="Stop after one round, including if drawn"
    )
    cmd.add_argument(
        "--no-window", action="store_true", help="Update the live viewer without opening a new tab"
    )
    cmd.add_argument(
        "--series",
        action="store_true",
        help="Optional extended cup. Two round wins per fight and two fight wins per matchup.",
    )
    cadence = cmd.add_mutually_exclusive_group()
    cadence.add_argument(
        "--responsive",
        action="store_true",
        help="Request a strategy every 2 game seconds (alias for --interval 2).",
    )
    cadence.add_argument(
        "--interval",
        type=int,
        metavar="SECONDS",
        help="Game seconds between requests, 1 to 60. Shorter intervals can use much more quota.",
    )
    cmd.add_argument(
        "--realtime",
        action="store_true",
        help="Keep playing while models update after kickoff. Defaults to a 2-second minimum gap. Skips busy intervals.",
    )
    cmd.add_argument("--name", help="Use a separate checkpoint folder")
    cmd.add_argument(
        "--turns",
        type=int,
        default=brains.DEFAULT_TURNS,
        help="Round length in two-second units. Default 30 (60 game seconds).",
    )
    cmd.add_argument(
        "--characters", nargs=2, type=str.upper, choices=brains.FIGHTERS, default=["ZEN", "GARNET"]
    )
    cmd.add_argument(
        "--port", type=int, help="Require this port instead of automatically finding a free one"
    )
    broadcast.intro_argument(cmd)
    a = cmd.parse_args(argv)
    if a.interval is not None and not 1 <= a.interval <= 60:
        cmd.error("--interval must be a whole number from 1 to 60.")
    a.interval = a.interval or 2
    a.mode = "demo" if a.action == "demo" else "live"
    a.preset = "max" if a.max else "standard"
    if a.mode == "demo" and a.max:
        cmd.error("The offline demo has no model settings.")
    if not 1 <= a.turns <= 30:
        cmd.error("Use --turns 1 through 30.")
    if a.port is not None and not 1024 <= a.port <= 65535:
        cmd.error("Use --port 1024 through 65535.")
    if len(set(a.characters)) != 2:
        cmd.error("Select two different fighters.")
    a.name = a.name or a.mode
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,48}", a.name):
        cmd.error("Use letters, digits, hyphens or underscores for your cup name.")
    return a


def settings(a):
    config = dict(
        mode=a.mode,
        turns=a.turns,
        characters=a.characters,
        preset=a.preset,
        scoring="rounds" if a.series else "single",
        refresh_frames=60 * a.interval,
        controller="situational-v1",
        format_version=3,
    )
    if a.realtime:
        config["realtime"] = True
    if a.mode == "live":
        config["selection"] = E.preset(a.preset)
    return config


def new_games():
    return [
        dict(
            id=id_,
            players=players[:],
            scores=[0, 0],
            rounds=[0, 0],
            history=[],
            reverse_final=bool(secrets.randbelow(2)),
            legs=[],
            winner=None,
            method=None,
        )
        for id_, players in zip(IDS, LINEUP)
    ]


def advance(games):
    games[1]["players"][1] = games[0]["winner"]
    games[3]["players"] = [games[1]["winner"], games[2]["winner"]]


def bracket(folder, mode, models, games, turns=brains.DEFAULT_TURNS, scoring="single"):
    """Only public model/effort IDs and result summaries enter the portable bracket."""
    data = {
        "mode": mode,
        "turns": turns,
        "scoring": scoring,
        "models": {
            k: {
                "id": model_report.clean(cfg.get("id")) or "Account default",
                "effort": model_report.clean(cfg.get("effort")),
            }
            for k, cfg in models.items()
            if k in E.NAMES
        },
        "games": [],
    }
    for g in games:
        stats = {}
        for leg in g["legs"]:
            for item in leg.get("model_turns", []):
                who = item["player"]
                if who not in E.NAMES:
                    continue
                stat = stats.setdefault(who, {"turns": 0, "reported": 0, "ids": []})
                values = {model_report.clean(m) for m in item.get("reported_models", [])} - {""}
                stat["turns"] += 1
                stat["reported"] += int(bool(values))
                stat["ids"] = sorted(set(stat["ids"]) | values)
        data["games"].append(
            dict(
                id=g["id"],
                winner=g["winner"],
                scores=g["scores"],
                count=len(g["legs"]),
                rounds=g["rounds"],
                history=g["history"],
                method=g["method"],
                last_hp=[
                    g["legs"][-1]["hp"][g["legs"][-1]["providers"].index(k)] for k in g["players"]
                ]
                if g["legs"] and "hp" in g["legs"][-1]
                else None,
                reports=stats,
            )
        )
    raw = json.dumps(data).replace("<", r"\u003c")
    html = TEMPLATE.read_text().replace("/*CUP_DATA*/null", raw)
    E.atomic(folder / "Bracket.html", html)


STAGE = {"P": "Play-in", "S1": "Semifinal 1", "S2": "Semifinal 2", "F": "Grand final"}
BOARD = ROOT / "Scoreboard-template.html"


def next_round(g, config):
    if g["winner"] or not all(g["players"]):
        raise ValueError("This matchup is not ready.")
    fight = sum(g["scores"]) + 1
    number = sum(g["rounds"]) + 1
    prev = g["legs"][-1] if g["legs"] else None
    attempt = prev["attempt"] + 1 if prev and not prev["winner"] else 1
    series = config["scoring"] == "rounds"
    chars = (
        config["characters"]
        if fight < 3
        else [n for n in brains.FIGHTERS if n not in config["characters"]]
    )
    flip = fight == 2 or (fight == 3 and g["reverse_final"])
    if not series:
        # Draw sides once and preserve them for any rematch.
        flip = g["reverse_final"]
    players = g["players"][::-1] if flip else g["players"][:]
    key = f"{g['id']}-F{fight}-R{number}" + (f"-A{attempt}" if attempt > 1 else "")
    label = f"{STAGE[g['id']]}  /  Fight {fight}  /  Round {number}" + (
        f"  /  Retry {attempt - 1}" if attempt > 1 else ""
    )
    if not series:
        label = f"Match {IDS.index(g['id']) + 1} of 4  /  {STAGE[g['id']]}" + (
            f"  /  Retry {attempt - 1}" if attempt > 1 else ""
        )
    return dict(
        series=series,
        refresh_frames=config["refresh_frames"],
        stage=g["id"],
        fight=fight,
        round=number,
        attempt=attempt,
        code=key,
        label=label,
        providers=players,
        characters=chars,
        before_rounds=g["rounds"][:],
        before_fights=g["scores"][:],
        limit=config["turns"] * brains.TURN_FRAMES,
    )


def record(g, summary, plan):
    # All counters follow bracket order. HP and player stats follow the two screen positions.
    if (
        plan["stage"] != g["id"]
        or plan["before_fights"] != g["scores"]
        or plan["before_rounds"] != g["rounds"]
        or g["winner"]
    ):
        raise ValueError("Round belongs to a different matchup.")
    if summary["providers"] != plan["providers"] or summary["characters"] != plan["characters"]:
        raise ValueError("Unexpected player order or characters.")
    side, reason = brains.outcome(summary["hp"], summary["elapsed_frames"], plan["limit"])
    leg = dict(plan, method=reason, winner=None, model_turns=summary.get("model_turns", []))
    for k in ("log", "plans", "elapsed_frames"):
        leg[k] = summary[k]
    leg["hp"] = [max(0, h) for h in summary["hp"]]
    for metric in ("attacks", "inputs", "requests"):
        if metric in summary:
            leg[metric] = summary[metric]
    if side is not None:
        leg["winner"] = leg["providers"][side]
        k = g["players"].index(leg["winner"])
        g["rounds"][k] += 1
    leg["after_rounds"] = g["rounds"][:]
    leg["fight_winner"] = None
    target = 2 if plan["series"] else 1
    if max(g["rounds"]) == target:
        k = g["rounds"].index(target)
        leg["fight_winner"] = g["players"][k]
        g["scores"][k] += 1
        g["history"].append(g["rounds"][:])
        g["rounds"] = [0, 0]
        if g["scores"][k] == target:
            g["winner"] = g["players"][k]
            g["method"] = "FIGHTS" if plan["series"] else reason
    leg["advanced"] = bool(g["winner"])
    leg["after_fights"] = g["scores"][:]
    g["legs"].append(leg)
    return leg


def screen_counts(g, leg, when):
    return [
        [leg[when + "_" + key][g["players"].index(p)] for p in leg["providers"]]
        for key in ("fights", "rounds")
    ]


def initialize_board(folder):
    folder.mkdir(exist_ok=True, parents=True)
    page = BOARD.read_text(encoding="utf-8")
    E.atomic(folder / "Scoreboard.html", page)
    E.atomic(folder / "Overlay.html", page.replace("<body>", '<body class="overlay">'))
    if not (folder / "score.js").is_file():
        E.atomic(folder / "score.js", "window.paint(null);")


def show_board(folder, g, leg, status, hp=None):
    counts = screen_counts(g, leg, "after" if status == "RESULT" else "before")
    payload = dict(
        status=status,
        series=leg.get("series", True),
        match=IDS.index(g["id"]) + 1,
        labels=leg.get("models_shown", []),
        stage=STAGE[g["id"]],
        fight=leg["fight"],
        round=leg["round"],
        attempt=leg["attempt"],
        names=[E.NAMES[n] for n in leg["providers"]],
        characters=leg["characters"],
        fights=counts[0],
        rounds=counts[1],
        hp=hp,
        limit=leg["limit"] // 60,
        mode=leg.get("mode", "live"),
    )
    if status == "RESULT":
        if not leg["winner"]:
            headline = leg["method"] + "  /  Rematch"
        else:
            headline = (
                E.NAMES[leg["winner"]]
                + " wins "
                + (
                    "the matchup"
                    if g["winner"]
                    else "the fight"
                    if leg["fight_winner"]
                    else "the round"
                )
                + "  /  "
                + leg["method"]
            )
        payload["headline"] = headline
    E.atomic(folder / "score.js", "window.paint(" + json.dumps(payload) + ");")


def publish(folder, state):
    games = state["games"]
    mode = state["options"]["mode"]
    bracket(
        folder, mode, state["models"], games, state["options"]["turns"], state["options"]["scoring"]
    )
    if mode == "live":
        model_report.publish(folder, state["models"], "live", model_report.rows(state), games)
    lines = [
        "AI Fight Cup   /   " + ("SCRIPTED DEMO" if mode == "demo" else "LIVE"),
        (
            "Scores count fights. Each fight needs two round wins. Each matchup needs two fight wins."
            if state["options"]["scoring"] == "rounds"
            else "One round per matchup. Win by KO or higher HP at the bell. Exact ties repeat."
        ),
        "HP values follow the names on screen. The bracket lists HP in bracket order.",
    ]
    stats = io.StringIO()
    table = csv.writer(stats)
    table.writerow(
        [
            "match",
            "position",
            "player",
            "character",
            "requests",
            "strategies",
            "commands",
            "observed_attacks",
            "final_hp",
            "seconds",
            "outcome",
        ]
    )
    n = 0
    for g in games:
        for leg in g["legs"]:
            n += 1
            tag = leg["code"]
            order = "   vs   ".join(
                f"{E.NAMES[p]} ({c}) {h} HP"
                for p, c, h in zip(leg["providers"], leg["characters"], leg["hp"])
            )
            who = E.NAMES.get(leg["winner"], "Rematch")
            lines += [
                "",
                f"{n:02d}   {tag}   {leg['label']}    {leg['elapsed_frames'] / 60:.2f} s",
                order,
                f"{leg['method']}   {who}",
            ]
            if "attacks" in leg:
                for i, provider in enumerate(leg["providers"]):
                    table.writerow(
                        [
                            tag,
                            "P" + str(i + 1),
                            E.NAMES[provider],
                            leg["characters"][i],
                            leg.get("requests", leg["plans"])[i],
                            leg["plans"][i],
                            leg["inputs"][i],
                            leg["attacks"][i],
                            leg["hp"][i],
                            round(leg["elapsed_frames"] / 60, 3),
                            leg["method"],
                        ]
                    )
                    lines.append(
                        f"P{i + 1} {E.NAMES[provider]}   {leg.get('requests', leg['plans'])[i]} requests   {leg['plans'][i]} strategies applied   {leg['inputs'][i]} commands   {leg['attacks'][i]} observed attacks"
                    )
            if leg["fight_winner"] and leg["series"]:
                lines.append(
                    E.NAMES[leg["fight_winner"]]
                    + " wins the fight   "
                    + scoreline(g, leg["after_rounds"])
                )
        if g["winner"]:
            lines.append(
                E.NAMES[g["winner"]]
                + (" wins the cup" if g["id"] == "F" else " advances")
                + (
                    "    " + scoreline(g, g["scores"])
                    if state["options"]["scoring"] == "rounds"
                    else ""
                )
            )
    E.atomic(folder / "FightStats.csv", stats.getvalue())
    E.atomic(folder / "Results.txt", "\n".join(lines) + "\n")


def scoreline(g, counts):
    return f"{E.NAMES[g['players'][0]]} {counts[0]} - {counts[1]} {E.NAMES[g['players'][1]]}"


def save(folder, state):
    E.atomic(folder / "results.json", json.dumps(state, indent=2))
    publish(folder, state)


def play(a, opts, g, plan, folder):
    args = ["local", "local", "--turns", str(a.turns), "--characters", *plan["characters"]]
    if a.port is not None:
        args.extend(["--port", str(a.port)])
    if a.no_window:
        args.append("--no-window")
    o = arena.arguments(args)
    o.cup = dict(opts, code=plan["code"].replace("-", ""), attempt=plan["attempt"])
    o.entrants = plan["providers"]
    if getattr(a, "viewer", False):
        o.viewer = (folder, plan)
        o.intro = a.intro
        if a.mode == "live":
            o.signal = broadcast.DecisionStatus(folder, plan["providers"], a.realtime)
    o.stop = threading.Event()
    o.update_board = lambda hp: show_board(
        folder, g, plan, "LIVE" if a.mode == "live" else "DEMO", hp
    )
    o.update_board([brains.START_HP] * 2)
    try:
        return arena.run(o)
    except BaseException:
        show_board(folder, g, plan, "PAUSED")
        raise


def tournament(a, folder):
    config = settings(a)
    results = folder / "results.json"
    old = json.loads(results.read_text()) if results.is_file() else None
    if old and old["options"] != config:
        raise RuntimeError(
            "Different settings or older tournament. Resume with the original settings or add --name season2."
        )
    games = old["games"] if old else new_games()
    initialize_board(folder)
    print(
        f"AI FIGHT CUP  |  {a.mode.upper()}  |  400 HP  |  {a.turns * 2} seconds maximum per round"
    )
    showing = getattr(a, "viewer", False)
    print(
        "First to two rounds wins the fight. First to two fights advances."
        if a.series
        else "Single elimination. One round per matchup. KO or most HP at the bell. Draws get a rematch."
    )
    print("Live scoreboard:", folder / "Scoreboard.html")
    print(
        f"Continuous play. At most one new pair of requests per {a.interval}s of gameplay. Busy intervals are skipped."
        if a.realtime
        else f"Synchronized play. Game waits for both strategies every {a.interval}s of gameplay."
    )
    if old and games[-1]["winner"]:
        publish(folder, old)
        if showing:
            broadcast.prepare(folder, not a.no_window)
            broadcast.result(folder, games[-1]["legs"][-1], old["models"])
        print(
            "Already completed. Champion:",
            E.NAMES[games[-1]["winner"]],
            "  Use --name for a new cup.",
        )
        return
    if a.mode == "demo":
        print("DEMO ONLY. Local test scripts take all five places.")
    else:
        n = (a.turns * brains.TURN_FRAMES + config["refresh_frames"] - 1) // config[
            "refresh_frames"
        ]
        rounds = 36 if a.series else 4
        print(
            f"Unlimited moves as the game permits. Up to {n} strategies per side per round. {n * 2 * rounds} gameplay calls for a full cup before draws or interrupted rounds."
        )
        print(
            f"With startup checks, up to {n * 2 * rounds + 5} total requests before retries. Each live launch that plays uses five real checks."
        )
        if not a.series:
            print(
                f"Individual maximum with one check: Grok or Perplexity {3 * n + 1} each, ChatGPT, Gemini or Claude {2 * n + 1} each. Actual quota costs vary."
            )

    if showing:
        broadcast.prepare(folder, not a.no_window, playing=True)
        broadcast.status(
            folder, "note", "Checking all five clients" if a.mode == "live" else "Offline rehearsal"
        )
    if not TEMPLATE.is_file():
        raise RuntimeError("Restore AI-Fight-Cup.html from the same FightArena release.")
    models = E.preflight(a.preset) if a.mode == "live" else {}
    if old and old["models"] != models:
        raise RuntimeError(
            "Model selections changed. Restore the original settings or start another cup with --name season2."
        )
    if a.mode == "live":
        if showing:
            broadcast.status(folder, "note", "Checking one real strategy from each entrant")
        turns = E.test_turn(models, a.interval, a.realtime)
        model_report.publish(folder / "preflight", models, "test", turns)
        print("All five clients returned valid strategies. The tournament can start.")
    opts = dict(config, models=models)
    state = old or dict(options=config, models=models, games=games)
    save(folder, state)
    for game in games:
        if game["winner"]:
            continue
        while not game["winner"]:
            plan = next_round(game, config)
            plan["mode"] = a.mode
            plan["models_shown"] = [broadcast.requested(models, k) for k in plan["providers"]]
            print("\n" + "=" * 60 + "\n" + plan["label"].upper())
            print(
                "  vs  ".join(
                    E.NAMES[k] + " [" + v + "]"
                    for k, v in zip(plan["providers"], plan["models_shown"])
                )
            )
            if a.series:
                print(
                    "Fights    "
                    + scoreline(game, game["scores"])
                    + "    /    Rounds    "
                    + scoreline(game, game["rounds"])
                )
            summary = play(a, opts, game, plan, folder)
            leg = record(game, summary, plan)
            advance(games)
            save(folder, state)
            show_board(folder, game, leg, "RESULT", leg["hp"])
            if showing:
                broadcast.result(folder, leg, models)
                if not (leg["advanced"] and leg["stage"] == "F"):
                    time.sleep(3)
            print(
                leg["label"],
                "  |  ",
                leg["method"],
                "  |  ",
                E.NAMES.get(leg["winner"], "Draw. Same round again."),
            )
            if a.series:
                print(
                    "Rounds   "
                    + scoreline(game, leg["after_rounds"])
                    + "   /   Fights   "
                    + scoreline(game, game["scores"])
                )
            if game["winner"]:
                print(game["id"], "winner:", E.NAMES[game["winner"]])
                E.atomic(folder / (game["id"] + ".html"), (folder / "Bracket.html").read_text())
                break
            if not leg["winner"] and leg["attempt"] % 3 == 0:
                print(
                    "Three consecutive draws. Pausing to protect quota. Repeat the command to continue this round."
                )
                if showing:
                    broadcast.status(folder, "note", "Three draws   /   Resume in Terminal")
                return
            if a.one_round or (a.one_fight and leg["fight_winner"]):
                break
        if not game["winner"] or a.one or a.one_round or a.one_fight:
            break
    if games[-1]["winner"]:
        print(f"\n{a.mode.upper()} CHAMPION   {E.NAMES[games[-1]['winner']]}")
    else:
        print("Saved. Run the same command to continue.")
    print("Open or refresh", folder / "Bracket.html")
    print("Results:", folder / "Results.txt")


def codex_options(profile):
    """Read advertised model options without a generation or any other provider."""
    brains.check_codex()
    cfg = E.preset(profile)["chatgpt"]
    rows = E.selection.catalog()
    print("Signed-in Codex CLI   /   advertised reasoning levels")
    for row in rows:
        key = model_report.clean(row.get("model"))
        if not key:
            continue
        levels = [
            model_report.clean(x.get("reasoningEffort"))
            for x in row.get("supportedReasoningEfforts", [])
            if isinstance(x, dict)
        ]
        print(f"   {key:26}   {', '.join(e for e in levels if e) or 'no levels supplied'}")
    model, top = E.selection.codex_max(rows, None if cfg["model"] == "auto" else cfg["model"])
    chosen = top if cfg["effort"] == "best" else cfg["effort"]
    print(
        f"Tournament preset [{profile}] requests {model} at {chosen}. Highest recognized solo level listed for it is {top}."
    )
    if not any(
        r.get("model") == model
        and any(x.get("reasoningEffort") == chosen for x in r.get("supportedReasoningEfforts", []))
        for r in rows
    ):
        raise RuntimeError("Configured level was not listed. Review models.toml.")
    print(
        "For Ultra availability check /model in interactive Codex and choose More reasoning. Ultra uses subagents. No moves requested."
    )


def main(argv=None):
    a = arguments(argv)
    if a.action == "codex":
        codex_options(a.preset)
        return
    if a.action == "lineup":
        models = {
            k: dict(id=None if v["model"] == "default" else v["model"], effort=v.get("effort"))
            for k, v in E.preset(a.preset).items()
        }
        report_dir = ROOT / "previews" / ("lineup-" + a.preset)
        model_report.publish(report_dir, models, "preset")
        bracket(
            report_dir, "blank", models, new_games(), a.turns, "rounds" if a.series else "single"
        )
        print("Offline preview of settings only:", report_dir / "Lineup.html")
        print("Bracket:", report_dir / "Bracket.html")
        return
    if a.action in ("check", "test"):
        if a.action == "check":
            print("Preview only. No move requests or fights.")
        models = E.preflight(a.preset)
        report_dir = ROOT / "previews" / (a.action + "-" + a.preset)
        if a.action == "test":
            turns = E.test_turn(models, a.interval, a.realtime)
            model_report.publish(report_dir, models, "test", turns)
        else:
            print(
                "Live play tests all five automatically. For a separate real test use bash cup.sh test"
                + (" --max" if a.max else "")
            )
            model_report.publish(report_dir, models, "preview")
        bracket(
            report_dir, "blank", models, new_games(), a.turns, "rounds" if a.series else "single"
        )
        print("Bracket:", report_dir / "Bracket.html")
        print("Model lineup:", report_dir / "Lineup.html")
        print("Model log:", report_dir / "Models.csv")
        return
    folder = ROOT / "cups" / a.name
    folder.mkdir(exist_ok=True, parents=True)
    if a.action == "board":
        initialize_board(folder)
        print("Open this local page in a browser:", folder / "Scoreboard.html")
        return
    with (folder / ".lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("This cup is already running.") from None
        if a.action == "watch":
            broadcast.prepare(folder, not a.no_window)
            broadcast.status(folder, "note", "Ready   /   Waiting for kickoff")
            return
        a.viewer = True
        try:
            tournament(a, folder)
        except BaseException:
            broadcast.status(folder, "note", "Paused  /  Check Terminal before resuming")
            raise


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        raise SystemExit(
            "\nInterrupted. Resume with the same command. An unfinished round restarts."
        )
    except (ValueError, RuntimeError, OSError, EOFError, subprocess.SubprocessError) as exc:
        hint = ""
        if "claude timed out" in str(exc).lower():
            hint = (
                "\nCheck /usage inside Claude Code. Run bash FightArena-Resume.sh to list saved cups."
                "\nFor a saved single-round synchronized cup, use bash FightArena-Resume.sh --resume CUP_NAME."
            )
        raise SystemExit(f"Stopped. {exc}{hint}") from None

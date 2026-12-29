"""Single-frame, local browser display for the live tournament."""

import argparse
import json
import platform
import subprocess
import threading
import time
from pathlib import Path

import entrants
import model_report

ROOT = Path(__file__).resolve().parent


def intro_seconds(value):
    seconds = int(value)
    if not 0 <= seconds <= 60:
        raise argparse.ArgumentTypeError("Use --intro 0 through 60 seconds.")
    return seconds


def intro_argument(parser):
    parser.add_argument(
        "--intro",
        type=intro_seconds,
        metavar="SECONDS",
        default=6,
        help="Hold the matchup card for 0 to 60 extra seconds before play (default 6).",
    )


def requested(models, key):
    if not models:
        return "Local script"
    name, effort = model_report.request(models[key])
    return name if effort in ("Pinned model", "Automatic") else name + "  /  " + effort


def status(folder, mode, message="", **data):
    if mode != "live":
        for name in ("current.jpg", ".next.jpg"):
            (folder / name).unlink(missing_ok=True)
    state = dict(seq=time.time_ns() // 1000, mode=mode, message=message, **data)
    entrants.atomic(
        folder / "show.js", "window.present(" + json.dumps(state, ensure_ascii=False) + ");"
    )


def details(leg, models):
    players = [
        dict(name=entrants.NAMES[p], model=requested(models, p), character=c)
        for p, c in zip(leg["providers"], leg["characters"])
    ]
    return dict(
        players=players,
        label=leg["label"],
        demo=not bool(models),
        code=leg["code"],
        limit=leg["limit"] // 60,
    )


class DecisionStatus:
    """Publish a complete snapshot, including on a browser refresh mid-fight."""

    def __init__(self, folder, players, realtime=False, names=None):
        self.names = names or entrants.NAMES
        self.realtime = realtime
        self.folder = folder
        self.players = players
        self.lock = threading.Lock()
        self.pending = {}
        self.info = {}
        self.moves = ["Ready", "Ready"]
        self.message = "Fighters ready"

    def send(self):
        status(self.folder, "live", self.message, moves=self.moves, **self.info)

    def action(self, side, move):
        with self.lock:
            self.moves[side - 1] = move.replace("_", " ")
            self.send()

    def __call__(self, turn, total, player, done=False):
        with self.lock:
            waiting = self.pending.setdefault(turn, set(self.players))
            if done:
                waiting.discard(player)
            who = " + ".join(self.names[n] for n in self.players if n in waiting)
            if self.realtime and turn > 1:
                self.message = f"Decision {turn}   ·   " + (
                    "Updating in play" if waiting else "In play"
                )
            elif waiting:
                self.message = f"Decision {turn} / {total}    ·    Waiting for {who}"
            else:
                self.message = (
                    f"Decision {turn}   ·   In play"
                    if self.realtime
                    else f"Decision {turn} / {total}    ·    In play"
                )
            self.send()


def prepare(folder, window, playing=False):
    if playing and not (ROOT / ".build" / "Broadcast.class").is_file():
        raise RuntimeError("The live viewer needs bash setup.sh first.")
    entrants.atomic(folder / "Watch.html", (ROOT / "Watch-template.html").read_text())
    status(folder, "note", "Preparing the arena")
    print("Live viewer:", folder / "Watch.html", flush=True)
    if window and platform.system() == "Darwin":
        subprocess.run(["open", str(folder / "Watch.html")], check=False)


def duel(o, folder, providers):
    """Reuse the corrected camera for standalone fight.sh games too."""
    names = {"codex": "ChatGPT", "gemini": "Gemini", "local": "Local"}
    configs = {"codex": dict(id=o.codex_model, effort=o.effort), "gemini": dict(id=o.gemini_model)}
    players = [
        dict(
            name=names[p],
            model=requested(configs, p) if p in configs else "Local script",
            character=o.characters[i],
        )
        for i, p in enumerate(providers)
    ]
    active = {i: "P" + str(i) + " " + names[p] for i, p in enumerate(providers, 1) if p != "local"}
    feed = DecisionStatus(folder, list(active), names=active)
    feed.info = dict(
        players=players, label="Single match", demo=not active, code=folder.name, limit=2 * o.turns
    )
    o.viewer = (folder, None)
    if active:
        o.duel_signal = feed
    prepare(folder, True, playing=True)
    return feed


def end_duel(feed, side, method, hp, frames):
    winner = (
        "Draw" if side is None else "P" + str(side + 1) + " " + feed.info["players"][side]["name"]
    )
    status(
        feed.folder,
        "result",
        "Draw" if side is None else "Match winner",
        **feed.info,
        winner=winner,
        method=method,
        hp=hp,
        seconds=round(frames / 60, 2),
        moves=[f"{n} HP" for n in hp],
    )


def start(o, env, feed=None):
    folder, leg = o.viewer
    if feed is None:
        models = o.cup["models"]
        feed = getattr(o, "signal", None) or DecisionStatus(folder, leg["providers"])
        feed.info = details(leg, models)
    feed.message = "Local controllers in play" if feed.info["demo"] else "Starting FightingICE"
    o.on_input = feed.action
    for name in ("current.jpg", ".next.jpg"):
        (folder / name).unlink(missing_ok=True)
    # Hold the player selections before starting Java or asking for game moves.
    # The viewer keeps the card visible until the first frame actually arrives.
    hold = getattr(o, "intro", 0)
    feed.info["intro"] = hold
    if hold:
        feed.message = "Matchup   /   " + str(feed.info["limit"]) + " second limit"
        feed.send()
        print(f"Matchup card for {hold} seconds. The game clock has not started.", flush=True)
        time.sleep(hold)
        feed.message = "Starting FightingICE"
    feed.send()
    env.update(CUP_PREVIEW=str((folder / "current.jpg").resolve()), CUP_PACE="yes")


def result(folder, leg, models):
    winner = entrants.NAMES.get(leg["winner"], "Draw")
    champion = bool(leg["advanced"] and leg["stage"] == "F")
    if champion:
        title = "Cup champion"
    elif leg["advanced"]:
        title = "Advances"
    elif leg["winner"]:
        title = "Fight winner" if leg.get("fight_winner") else "Round winner"
    else:
        title = "Rematch required"
    status(
        folder,
        "result",
        title,
        **details(leg, models),
        winner=winner,
        method=leg["method"],
        hp=leg["hp"],
        seconds=round(leg["elapsed_frames"] / 60, 2),
        moves=[f"{n} HP" for n in leg["hp"]],
        champion=champion,
    )

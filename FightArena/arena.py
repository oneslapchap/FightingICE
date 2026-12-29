"""Launch the actual Java game, start two pyftg controllers and save the score."""

import argparse
import asyncio
import errno
import json
import platform
import socket
import subprocess
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path

from pyftg.socket.aio.gateway import Gateway

import brains
import broadcast
import entrants
import tactics
import timing
from fighter import Fighter

ROOT = Path(__file__).resolve().parent
GAME = ROOT / "FightingICE7.1"
MATCHES = ROOT / "matches"
PROVIDERS = ("local", "codex", "gemini")


def arguments(argv=None):
    cli = argparse.ArgumentParser(
        description="One FightingICE match. The clock uses two-second units. Inputs can change every frame."
    )
    cli.add_argument("p1", nargs="?", choices=(*PROVIDERS, "menu"), default="local")
    cli.add_argument("p2", nargs="?", choices=PROVIDERS, default="local")
    cli.add_argument(
        "--turns",
        type=int,
        help="1-30 two-second clock units (default 30 for up to 60 seconds)",
    )
    cli.add_argument(
        "--port",
        type=int,
        help="Require a particular game port. Default tries 31415, then a free port.",
    )
    cli.add_argument("--no-window", action="store_true", help="use lightweight mode")
    cli.add_argument("--codex-model", help="optional model ID available to your Codex CLI")
    cli.add_argument(
        "--gemini-model",
        help="Gemini slug from agy models (default from models.toml)",
    )
    cli.add_argument(
        "--characters", nargs=2, type=str.upper, choices=brains.FIGHTERS, default=["ZEN", "GARNET"]
    )
    cli.add_argument("--max", action="store_true", help="Request the [max] models from models.toml")
    cli.add_argument(
        "--preview",
        action="store_true",
        help="Show selections without playing or prompting a model",
    )
    broadcast.intro_argument(cli)
    o = cli.parse_args(argv)
    o.auto_port = o.port is None
    if o.auto_port:
        o.port = 31415
    if not 1024 <= o.port <= 65535:
        cli.error("Use a port between 1024 and 65535.")
    if o.p1 == "menu" and o.no_window:
        cli.error("Menus require a window.")
    if o.turns is None:
        o.turns = brains.DEFAULT_TURNS
    if not 1 <= o.turns <= 30:
        cli.error("--turns must be between 1 and 30.")
    return o


def java_command(o):
    mac = platform.system() == "Darwin"
    if mac and platform.machine() != "arm64":
        raise RuntimeError("Run from an Apple Silicon terminal with native Python.")
    native = "macos/arm64" if mac else "linux/amd64"
    cp = f"FightingICE.jar:./lib/*:./lib/lwjgl/*:./lib/lwjgl/natives/{native}/*:./lib/grpc/*"
    if getattr(o, "viewer", False):
        cp = str(ROOT / ".build") + ":" + cp
        cmd = ["java", "-Djava.awt.headless=true"]
    else:
        cmd = ["java"] + (["-XstartOnFirstThread"] if mac else [])
    # The engine ends each HP round at zero HP or the frame limit.
    cmd += [
        "-cp",
        cp,
        "Broadcast" if getattr(o, "viewer", False) else "Main",
        "--port",
        str(o.port),
        "--limithp",
        str(brains.START_HP),
        str(brains.START_HP),
        "--mute",
    ]
    if o.p1 != "menu":
        cmd += ["-r", "1", "-f", str(brains.TURN_FRAMES * o.turns)]
    if o.p1 in PROVIDERS:
        cmd += ["--pyftg-mode", "--input-sync", "--non-delay", "2"]
        if getattr(o, "viewer", False):
            cmd.append("--headless-mode")
        elif o.no_window:
            cmd += ["--lightweight-mode"]
    return cmd


class PortInUse(RuntimeError):
    """The Java process could not bind its local game socket."""


def wait_ready(engine, logfile):
    deadline = time.monotonic() + 60
    while True:
        status = engine.poll()
        output = logfile.read_text(errors="replace")
        # FightingICE 7.1 continues running and prints "Waiting to launch a game"
        # even if its ServerSocket failed to bind. Check failures first.
        if any(
            "java.net.BindException" in line and "address already in use" in line.lower()
            for line in output.splitlines()
        ):
            raise PortInUse("Address already in use")
        if "Fail to start gRPC server" in output or "java.net.BindException" in output:
            reason = "FightingICE could not start the game server"
            break
        if status is not None:
            reason = f"FightingICE exited during startup (code {status})"
            break
        if "Waiting to launch a game" in output and "Socket server is started" in output:
            return
        if time.monotonic() >= deadline:
            reason = "FightingICE did not become ready in 60 seconds"
            break
        time.sleep(0.1)
    detail = next(
        (
            line.strip()[:250]
            for line in output.splitlines()
            if "Exception" in line or "Error:" in line
        ),
        "",
    )
    raise RuntimeError(f"{reason}. {detail} See {logfile}.")


def stop_engine(engine):
    """Only stop the child created by this invocation."""
    if engine.poll() is None:
        engine.terminate()
        try:
            engine.wait(timeout=5)
        except subprocess.TimeoutExpired:
            engine.kill()
            engine.wait()


def start_engine(o, env, logfile):
    # No gateway or model gameplay requests are started until this succeeds.
    # An explicit --port is strict. Only a confirmed bind collision is retried.
    for attempt in range(1, 5):
        print(f"Starting FightingICE on 127.0.0.1:{o.port}. Log: {logfile}")
        with logfile.open("w") as out:
            engine = subprocess.Popen(
                java_command(o),
                cwd=getattr(o, "engine_dir", GAME),
                env=env,
                stdout=out,
                stderr=subprocess.STDOUT,
            )
        try:
            wait_ready(engine, logfile)
            return engine
        except PortInUse:
            stop_engine(engine)
            if not o.auto_port:
                raise RuntimeError(
                    f"Port {o.port} is busy. Omit --port for automatic selection. See {logfile}."
                ) from None
            if attempt == 4:
                raise RuntimeError(
                    f"Four local ports were busy. Last port {o.port}. See {logfile}."
                ) from None
            failed = logfile.parent / f"startup-{attempt}-port-{o.port}"
            failed.mkdir()
            logfile.rename(failed / logfile.name)
            previous = o.port
            o.port = choose_port(0, True)
            print(f"Port {previous} became busy. Retrying on {o.port}.")
        except BaseException:
            stop_engine(engine)
            raise


async def fight(o, bots):
    gateway = Gateway(host="127.0.0.1", port=o.port)
    try:
        for bot in bots:
            gateway.register_ai(bot.name(), bot)
        await asyncio.wait_for(
            gateway.run_game(o.characters, [b.name() for b in bots], 1),
            timeout=None if getattr(o, "cup", {}).get("mode") == "live" else 75 + 360 * o.turns,
        )
        if any(b.result is None or not b.frames for b in bots):
            raise RuntimeError("Incomplete match. Check the game log and socket settings.")
    finally:
        if hasattr(o, "pair"):
            o.pair.close()
        elif hasattr(o, "stop"):
            o.stop.set()
        await gateway.close()


def choose_port(preferred, automatic):
    """Probe only on launch. Keep an explicit --port strict and never stop another process."""

    def available(port):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.bind(("127.0.0.1", port))
            probe.listen(1)
            return probe.getsockname()[1]

    try:
        return available(preferred)
    except OSError as exc:
        if exc.errno != errno.EADDRINUSE:
            raise
        if not automatic:
            raise RuntimeError(
                f"Port {preferred} is busy. Omit --port for automatic selection."
            ) from None
    other = available(0)
    print(f"Port {preferred} is busy. Using free port {other} for this game.")
    return other


def run(o):
    if not o.preview:
        if not (GAME / "FightingICE.jar").is_file():
            raise RuntimeError("Missing game files. Run bash setup.sh first.")
        o.port = choose_port(o.port, o.auto_port)
    elif o.p1 == "menu":
        print("Preview only. No window opened.")
        return
    env = dict(brains.child_env(), SERVER_HOST="127.0.0.1")
    if o.p1 == "menu":
        subprocess.run(java_command(o), cwd=GAME, env=env, check=True)
        return
    if hasattr(o, "cup"):
        providers = o.entrants
        o.effort = None
        ignore_config = False
        print(
            f"{o.cup['mode'].upper()}    P1 {providers[0]} ({o.characters[0]}) vs "
            f"P2 {providers[1]} ({o.characters[1]})    {o.turns * 2} second limit"
        )
    else:
        providers = [o.p1, o.p2]
        print(
            f"P1 {o.p1} vs P2 {o.p2}  |  {o.characters[0]} vs {o.characters[1]}  |  {o.turns * 2} second limit"
        )
        cap = (
            o.turns * brains.TURN_FRAMES + tactics.DEFAULT_INTERVAL - 1
        ) // tactics.DEFAULT_INTERVAL
        print(
            f"Maximum: {cap * providers.count('codex')} Codex CLI turns, "
            f"{cap * providers.count('gemini')} Antigravity CLI turns. Ctrl+C stops the match."
        )
        ignore_config = False
        lineup = entrants.preset("max" if o.max else "standard")
        o.effort = None
        if "codex" in providers:
            cfg = lineup["chatgpt"]
            if o.codex_model:
                cfg = dict(cfg, model=o.codex_model, effort="best" if o.max else cfg["effort"])
            chosen = entrants.resolve("chatgpt", cfg)
            o.codex_model, o.effort, ignore_config = (
                chosen["id"],
                chosen["effort"],
                chosen["ignore"],
            )
            print(
                f"Codex  |  {o.codex_model or 'CLI default'}  |  effort {o.effort or 'CLI default'}"
            )
        if "gemini" in providers:
            o.gemini_model = brains.check_gemini(o.gemini_model or lineup["gemini"]["model"], True)
            print(
                f"Google Antigravity  |  {o.gemini_model}  |  AI credit overages off for these turns"
            )
    if o.preview:
        print("Preview only. No moves requested.")
        return
    folder = MATCHES / datetime.now().strftime("%Y-%m-%d_%H-%M-%S_%f")
    folder.mkdir(parents=True)
    direct_view = None
    if not hasattr(o, "cup") and not o.no_window:
        direct_view = broadcast.duel(o, folder, providers)
    if getattr(o, "viewer", False):
        broadcast.start(o, env, direct_view)
    records = folder / "decisions.jsonl"
    log_lock = threading.Lock()

    def log(event):
        with log_lock, records.open("a", encoding="utf-8") as file:
            file.write(json.dumps(event, separators=(",", ":")) + "\n")

    bots = [Fighter(i, provider, o, log, ignore_config) for i, provider in enumerate(providers, 1)]
    log(
        {
            "event": "start",
            "mode": getattr(o, "cup", {}).get("mode", "duel"),
            "characters": o.characters,
            "codex_effort": o.effort,
            "providers": providers,
            "turns": o.turns,
            "strategy_frames": bots[0].interval,
            "gemini_model": o.gemini_model if "gemini" in providers else None,
            "codex_model": (o.codex_model or "CLI default") if "codex" in providers else None,
        }
    )
    logfile = folder / "engine.log"
    # Isolate all native engine output, including the automatic .dat file.
    # Only game inputs are linked. The engine's log directory is disposable.
    with tempfile.TemporaryDirectory(prefix="fightarena-") as work:
        o.engine_dir = Path(work)
        for name in ("FightingICE.jar", "lib", "data"):
            (o.engine_dir / name).symlink_to(GAME / name)
        engine = None
        try:
            engine = start_engine(o, env, logfile)
            if getattr(o, "cup", {}).get("realtime"):
                o.pair = timing.Realtime(bots[0].interval, o.stop)
                print(
                    "Continuous play after the opening decisions. Both strategies update together."
                )
            else:
                print(
                    "Game server ready. Connecting both fighters. Pauses during model choices are expected."
                )
            asyncio.run(fight(o, bots))
        except BaseException:
            if direct_view:
                broadcast.status(folder, "note", "Match stopped   /   Check Terminal")
            log({"event": "incomplete", "attempts": [b.count for b in bots]})
            raise
        finally:
            if engine is not None:
                stop_engine(engine)
    hp = list(bots[0].result.remaining_hps)
    frames = bots[0].result.elapsed_frame
    side, method = brains.outcome(hp, frames, brains.TURN_FRAMES * o.turns)
    hp = [max(0, h) for h in hp]
    if direct_view:
        broadcast.end_duel(direct_view, side, method, hp, frames)
    winner = "Draw" if side is None else bots[side].name() + " wins"
    summary = {
        "event": "finish",
        "characters": o.characters,
        "models": [o.codex_model, o.gemini_model],
        "codex_effort": o.effort,
        "result": winner,
        "hp": hp,
        "method": method,
        "scoring": "rounds",
        "turns": o.turns,
        "elapsed_frames": bots[0].result.elapsed_frame,
        "plans": [b.applied for b in bots],
        "requests": [b.count for b in bots],
        "inputs": [b.input_count for b in bots],
        "attacks": [b.attack_count for b in bots],
        "observed_actions": [sorted(b.actions) for b in bots],
    }
    summary["log"] = str(records.relative_to(ROOT))
    if hasattr(o, "cup"):
        summary["model_turns"] = [entry for bot in bots for entry in bot.model_turns]
        summary.update(mode=o.cup["mode"], providers=providers, models=o.cup["models"])
    log(summary)
    (MATCHES / "latest.json").write_text(json.dumps(summary, indent=2))
    print(f"\n{winner} by {method}   P1 {hp[0]} HP  |  P2 {hp[1]} HP   ({frames / 60:.2f} seconds)")
    for bot in bots:
        print(
            f"{bot.label}    {bot.count} requests    {bot.applied} strategies applied    {bot.input_count} commands    {bot.attack_count} observed attacks"
        )
    print("Match log:", records.relative_to(ROOT))
    return summary


if __name__ == "__main__":
    try:
        run(arguments())
    except KeyboardInterrupt:
        raise SystemExit("\nStopped. No new plans will be requested.")
    except (RuntimeError, ValueError, OSError, subprocess.SubprocessError, EOFError) as error:
        raise SystemExit(f"Stopped: {type(error).__name__} {error}") from None

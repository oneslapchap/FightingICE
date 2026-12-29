"""Five non-interactive clients using their own saved logins. No manual relay or API-key route."""

import json
import re
import shutil
import subprocess
import tempfile
import tomllib
from pathlib import Path
from time import monotonic

import brains
import model_report
import selection
import tactics
import timing

NAMES = {
    "chatgpt": "ChatGPT",
    "gemini": "Gemini",
    "claude": "Claude",
    "grok": "Grok",
    "perplexity": "Perplexity",
}
CONFIG = Path(__file__).with_name("models.toml")


def atomic(path, content):
    path.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.NamedTemporaryFile(
        mode="w", dir=path.parent, encoding="utf-8", delete=False
    ) as f:
        f.write(content)
    Path(f.name).replace(path)


def decode(raw):
    if not isinstance(raw, str) or len(raw) > 32000:
        raise ValueError("Invalid response size.")
    text = re.sub(r"^\x60{3}(?:json)?\s*|\s*\x60{3}$", "", raw.strip(), flags=re.IGNORECASE)

    def unique(items):
        if len(items) != len(dict(items)):
            raise ValueError("Duplicate move field.")
        return dict(items)

    obj = json.loads(text, object_pairs_hook=unique)
    return brains.parse_plan(json.dumps(obj))


def cli(cmd, timeout=300):
    with tempfile.TemporaryDirectory(prefix="live-cup-") as cwd:
        try:
            p = timing.run_client(
                cmd,
                cwd=cwd,
                env=brains.child_env(),
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
        except subprocess.TimeoutExpired:
            raise RuntimeError(f"{cmd[0]} timed out. Check usage before resuming.") from None
    if p.returncode:
        # Keep stdout, credential metadata and raw provider logs out of the report.
        clue = "Check login, model, effort and quota."
        if cmd[0] == "perplexity":
            clue = {
                5: "Computer requested interactive approval.",
                6: "Computer is unavailable on this account.",
                9: "Check Computer balance and spending limits.",
            }.get(p.returncode, clue)
        raise RuntimeError(f"{cmd[0]} exited {p.returncode}. {clue}")
    return p.stdout


def preset(name):
    with CONFIG.open("rb") as f:
        section = tomllib.load(f).get(name, {})
    if set(section) != set(NAMES):
        raise ValueError(f"Check all five entries under [{name}] in models.toml.")
    for key, cfg in section.items():
        if not isinstance(cfg, dict) or not cfg.get("model") or set(cfg) - {"model", "effort"}:
            raise ValueError(f"Check {key} model and effort in models.toml.")
        if not all(
            isinstance(s, str) and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_./:+ -]{0,89}", s)
            for s in cfg.values()
        ):
            raise ValueError(f"Invalid {key} model or effort in models.toml.")
        if key in ("chatgpt", "claude", "grok") and not cfg.get("effort"):
            raise ValueError(f"Set the effort for {key} in models.toml.")
        if key == "gemini" and "effort" in cfg:
            raise ValueError("Include Gemini effort in its model slug.")
    return section


def computer_ultra(catalog):
    """Choose only a mode advertised as Ultra. An individual model effort isn't a mode."""

    def scan(value):
        if isinstance(value, str):
            if value.lower().strip() == "ultra":
                return "ultra"
        elif isinstance(value, list):
            for entry in value:
                match = scan(entry)
                if match:
                    return match
        elif isinstance(value, dict):
            keys = (
                "slug",
                "key",
                "value",
                "model",
                "id",
                "name",
                "label",
                "display_name",
                "displayName",
                "mode",
            )
            names = [value[k].strip() for k in keys if isinstance(value.get(k), str)]
            if any(s.lower() == "ultra" for s in names):
                return "ultra"
            for key, entry in value.items():
                if "effort" in key.lower() or key in keys and isinstance(entry, str):
                    continue
                if key.lower() == "ultra":
                    return "ultra"
                match = scan(entry)
                if match:
                    return match
        return None

    mode = scan(catalog)
    if not mode:
        raise RuntimeError(
            "Ultra mode was not confirmed. Run perplexity computer models --efforts and set a listed mode or model and effort in models.toml."
        )
    return mode


def resolve(name, cfg):
    model = cfg["model"]
    level = cfg.get("effort")
    if name == "chatgpt":
        ignore = brains.check_codex()
        rows = selection.catalog()
        model, best = selection.codex_max(rows, None if model == "auto" else model)
        if level == "best":
            level = best
        if not any(
            r.get("model") == model
            and any(s["reasoningEffort"] == level for s in r["supportedReasoningEfforts"])
            for r in rows
        ):
            raise RuntimeError("Codex did not list the requested effort. Check /model.")
        return dict(id=model, effort=level, ignore=ignore)
    if name == "gemini":
        chosen = brains.check_gemini(None if model == "auto" else model, True)
        return dict(id=chosen)
    if not shutil.which(name):
        raise RuntimeError(f"Missing {name}. See README.md for installation.")
    if name == "claude":
        status = json.loads(cli(["claude", "auth", "status"], 25))
        if not status.get("loggedIn") or str(status.get("authMethod", "")).lower() not in (
            "claude.ai",
            "claudeai",
            "oauth",
        ):
            raise RuntimeError("Use claude auth login with a Claude subscription.")
        if "--effort" not in cli(["claude", "--help"], 20):
            raise RuntimeError("Upgrade Claude Code to a version with --effort.")
    elif name == "grok":
        if "--effort" not in cli(["grok", "--help"], 20):
            raise RuntimeError("Install current Grok Build, then run grok login.")
        print("  Grok sign-in and allowed effort need a real test turn.")
    elif name == "perplexity":
        status = json.loads(cli(["perplexity", "account", "status", "--json"], 30))
        comp = status.get("capabilities", {}).get("computer", {})
        if (
            not status.get("signed_in")
            or not comp.get("allowed")
            or comp.get("out_of_credits")
            or comp.get("out_of_budget")
        ):
            raise RuntimeError(
                "Check perplexity login --account-only and perplexity account status."
            )
        if model.lower() == "ultra" and not level:
            model = computer_ultra(
                json.loads(cli(["perplexity", "computer", "models", "--efforts", "--json"], 30))
            )
        elif model == "default":
            model = None
    else:
        raise ValueError("Unrecognized entrant.")
    return dict(id=model, effort=level)


def preflight(section):
    lineup = preset(section)
    models = {}
    print(f"\nAI FIGHT CUP   /   {section.upper()}   /   5 LIVE CLIs")
    print("Selected settings only. CLI model fields are logged separately if supplied.")
    if "fable" in lineup["claude"]["model"].lower():
        print("Fable uses paid usage credits from the first request on Claude Pro.")
    print("Perplexity uses Computer allowances or credits. Check top-ups before play.")
    failed = []
    for name, cfg in lineup.items():
        try:
            opt = resolve(name, cfg)
            print(
                f"{NAMES[name]:11}   {opt['id'] or 'account default'}   {opt.get('effort') or ''}"
            )
            models[name] = opt
        except (
            OSError,
            ValueError,
            RuntimeError,
            subprocess.SubprocessError,
            KeyError,
            TypeError,
        ) as err:
            print(f"{NAMES[name]:11}   CHECK   {err}")
            failed.append(name)
    if failed:
        raise RuntimeError("Fix these clients before starting: " + ", ".join(failed))
    return models


def unpack(raw):
    # Process only the final answer as moves. No text fallback that spends another request.
    try:
        obj = json.loads(raw)
    except ValueError:
        return decode(raw), {}
    if isinstance(obj, dict) and set(obj) == set(brains.SLOTS):
        return decode(raw), {}
    if not isinstance(obj, dict) or obj.get("is_error") or obj.get("error"):
        raise ValueError("The client did not return a successful plan.")
    result = next(
        (
            obj.get(k)
            for k in (
                "result",
                "response",
                "text",
                "content",
                "message",
                "output",
                "output_text",
                "answer",
            )
            if obj.get(k)
        ),
        None,
    )
    if isinstance(result, dict) and set(result) != set(brains.SLOTS):
        result = result.get("content") or result.get("text") or result.get("result")
    if isinstance(result, list):
        result = "".join(
            p.get("text", "")
            for p in result
            if isinstance(p, dict) and p.get("type") in ("text", "output_text")
        )
    if isinstance(result, dict):
        result = json.dumps(result)
    return decode(result), model_report.metadata(obj)


def decision(name, prompt, cfg):
    model = cfg["id"]
    effort = cfg.get("effort")
    if name == "chatgpt":
        return brains.codex_plan(prompt, model, cfg["ignore"], effort)
    if name == "gemini":
        return brains.gemini_plan(prompt, model)
    if name == "claude":
        cmd = [
            "claude",
            "-p",
            prompt,
            "--output-format",
            "json",
            "--tools",
            "",
            "--no-session-persistence",
            "--strict-mcp-config",
            "--mcp-config",
            '{"mcpServers":{}}',
            "--model",
            model,
            "--effort",
            effort,
        ]
        return unpack(cli(cmd))
    if name == "grok":
        cmd = [
            "grok",
            "--no-auto-update",
            "--sandbox",
            "read-only",
            "--no-memory",
            "--no-subagents",
            "--disable-web-search",
            "--output-format",
            "json",
            "--model",
            model,
            "--effort",
            effort,
            "-p",
            prompt,
        ]
        return unpack(cli(cmd))
    if name == "perplexity":
        with tempfile.TemporaryDirectory(prefix="live-answer-") as cwd:
            path = Path(cwd) / "answer.txt"
            cmd = [
                "perplexity",
                "computer",
                "exec",
                "--non-interactive",
                "--json",
                "--usage",
                "--device",
                "cloud",
                "--incognito",
                "--no-gpu",
                "--no-save-assets",
                "--no-project",
                "--timeout",
                "270s",
                "--output-last-message",
                str(path),
            ]
            if model:
                cmd.extend(["--model", model])
            if effort:
                cmd.extend(["--effort", effort])
            events = cli([*cmd, prompt])
            if not path.is_file():
                raise RuntimeError("Computer did not return a final answer.")
            return decode(path.read_text()), model_report.metadata(events)
    raise ValueError("Only CLI entrants can play.")


def decide(name, state, opts, stop):
    if stop.is_set():
        raise RuntimeError("Match already stopped.")
    if opts["mode"] == "demo":
        attempt = opts.get("attempt", 1)
        change = 0 if attempt == 1 else 2 if attempt % 2 == 0 else 3
        return tactics.demo(list(NAMES).index(name) + change), {"fixture": True}
    if name not in NAMES or opts["mode"] != "live":
        raise ValueError("Invalid live player.")
    try:
        return decision(name, brains.prompt_for(state), opts["models"][name])
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        stop.set()
        if isinstance(exc, subprocess.TimeoutExpired):
            raise RuntimeError(f"{NAMES[name]} timed out.") from None
        raise RuntimeError(f"{NAMES[name]} stopped. {exc}") from None


def test_turn(models, interval=15, realtime=False):
    # Same representative initial state for all five. Exactly one CLI invocation per entrant.
    def player(name, x):
        return dict(
            character=name,
            hp=brains.START_HP,
            energy=0,
            super_cost=brains.SUPER_COST[name],
            x=x,
            state="STAND",
            action="STAND",
            recovery=0,
            can_act=True,
        )

    state = dict(
        frame=0,
        you=player("ZEN", 240),
        opponent=player("GARNET", 720),
        distance=480,
        turns_left_including_this=(59 // interval) + 1,
        strategy_seconds=interval,
        realtime=realtime,
        seconds_left=60,
        incoming_projectiles=0,
        your_previous_plan={},
    )
    print("Five test turns. Uses account allowances. No game results will be saved.")
    failed = []
    rows = []
    for name, cfg in models.items():
        try:
            start = monotonic()
            plan, metadata = decision(name, brains.prompt_for(state), cfg)
            seconds = round(monotonic() - start, 3)
            ids = metadata.get("reported_models", [])
            rows.append(dict(player=name, turn=1, reported_models=ids, response_seconds=seconds))
            print(
                f"{NAMES[name]}   Selected {cfg.get('id') or 'default'}   |   CLI model fields   {', '.join(ids) or 'not supplied'}"
            )
            print(f"{NAMES[name]:11}   OK   {seconds:.2f}s   " + tactics.brief(plan))
        except (RuntimeError, ValueError, OSError, subprocess.SubprocessError) as e:
            print(
                f"{NAMES[name]:11}   FAILED   {e if not isinstance(e, subprocess.TimeoutExpired) else 'timeout'}"
            )
            failed.append(name)
    if failed:
        raise RuntimeError("No replacement bots. Check " + ", ".join(failed))
    return rows

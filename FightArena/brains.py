"""Only structured game observations cross the provider boundary. No game images or source files."""

import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import model_report
import tactics
import timing

FIGHTERS = ("ZEN", "GARNET", "LUD", "NEZ")
SUPER_COST = dict(ZEN=150, GARNET=100, LUD=200, NEZ=150)
# Duration in frames and base hit damage from the four 7.1 Motion.csv files.
SPECIALS = {
    "ZEN": ((60, 20), (60, 40), (60, 25), (48, 120)),
    "GARNET": ((49, 30), (96, 40), (60, 20), (48, 120)),
    "LUD": ((60, 20), (60, 60), (60, 20), (80, 150)),
    "NEZ": ((40, 15), (60, 40), (60, 25), (48, 120)),
}
# --turns sets the clock in two-second units. Input has no slot count.
TURN_FRAMES = 120
DEFAULT_TURNS = 3600 // TURN_FRAMES
SCHEMA = tactics.SCHEMA
SLOTS = tuple(tactics.RULES)


START_HP = 400


def outcome(hp, frames, limit):
    """Return zero-based winning side and result, with no points for an exact tie."""
    if len(hp) != 2 or not all(type(h) is int and h <= START_HP for h in hp):
        raise ValueError("Invalid HP counters.")
    if not 0 < frames <= limit:
        raise ValueError("Invalid round length.")
    if max(hp) <= 0:
        return None, "DOUBLE KO"
    if min(hp) <= 0:
        return int(hp[1] > hp[0]), "KO"
    if frames != limit:
        raise ValueError("Incomplete round without a KO. Resume this round.")
    if hp[0] == hp[1]:
        return None, "DRAW"
    return int(hp[1] > hp[0]), "TIME"


PREFERRED_GEMINI = ("gemini-4-hydrogen-low", "gemini-helium-low", "gemini-4-hydrogen-medium")


def prompt_for(state):
    name = state["you"]["character"]
    specials = ", ".join(
        f"{key} {duration}f/{power}dmg"
        for key, (duration, power) in zip(
            ("fireball", "uppercut", "slide", "super"), SPECIALS[name]
        )
    )
    horizon = (
        "Play continuously. Your strategy will go into effect after both replies arrive. "
        f"Refresh requests come at most once per {state['strategy_seconds']} game seconds. Choose a robust policy. "
        if state.get("realtime")
        else f"Choose your own strategy for the next {state.get('strategy_seconds', 15)} game seconds. "
    )
    return (
        f"Play {name} vs {state['opponent']['character']} in FightingICE. Win by KO or higher HP at the bell. "
        f"{horizon}"
        "Both players decide simultaneously. Local inputs use your choices at every opportunity, with no move cap. "
        "Reconsider based on damage and opponent patterns. Close range about 100px, mid up to 220px, far beyond. "
        "Each range alternates its main and _mix option, so mix attacks and movement. Jump is forward. "
        "Punish is a close opening. Threats, enemy guard and your air state override normal range choices. "
        f"Charged applies when meter is ready for super requiring {SUPER_COST[name]} energy. "
        f"Specials: {specials}. Use no tools. Output only one JSON object. Include every key exactly once. "
        "Each value must be one exact word chosen from that key's space-separated options. "
        + json.dumps(tactics.RULES, separators=(",", ":"))
        + "\nCurrent observation: "
        + json.dumps(state, separators=(",", ":"))
    )


def parse_plan(raw):
    def unique(pairs):
        if len(pairs) != len(dict(pairs)):
            raise ValueError("Duplicate strategy field.")
        return dict(pairs)

    return tactics.validate(json.loads(raw, object_pairs_hook=unique))


def local_plan(state, side):
    return tactics.demo(side - 1)


def child_env():
    # This edition uses saved CLI sign-ins only. Strip keys and cloud routing overrides.
    return {
        k: v
        for k, v in os.environ.items()
        if k
        not in {
            "ANTHROPIC_API_KEY",
            "ANTHROPIC_AUTH_TOKEN",
            "ANTHROPIC_BASE_URL",
            "PERPLEXITY_API_KEY",
            "PPLX_API_KEY",
            "CLAUDE_CODE_OAUTH_TOKEN",
            "XAI_API_KEY",
            "GROK_API_KEY",
            "XAI_BASE_URL",
            "CLAUDE_CODE_USE_BEDROCK",
            "CLAUDE_CODE_USE_VERTEX",
            "CLAUDE_CODE_USE_FOUNDRY",
            "GEMINI_API_KEY",
            "GOOGLE_API_KEY",
            "CODEX_API_KEY",
            "OPENAI_API_KEY",
            "GOOGLE_GEMINI_BASE_URL",
            "AGY_ADC_AUTH",
            "GOOGLE_APPLICATION_CREDENTIALS",
            "GOOGLE_CLOUD_QUOTA_PROJECT",
            "GOOGLE_CLOUD_LOCATION",
            "GOOGLE_CLOUD_PROJECT",
            "GOOGLE_GENAI_USE_VERTEXAI",
            "CLOUDSDK_AUTH_ACCESS_TOKEN",
        }
    }


def check_codex():
    if not shutil.which("codex"):
        raise RuntimeError("Codex CLI is missing. Install it, then run codex login.")
    status = subprocess.run(
        ["codex", "login", "status"], env=child_env(), capture_output=True, text=True, timeout=15
    )
    if status.returncode:
        raise RuntimeError("Check codex login status, then run codex login.")
    info = status.stdout + status.stderr
    if "api key" in info.lower():
        raise RuntimeError(
            "Codex CLI reports API key billing. Use codex login with ChatGPT for this starter."
        )
    if "chatgpt" not in info.lower():
        raise RuntimeError("Could not confirm ChatGPT login. Check codex login status.")
    help_text = subprocess.run(
        ["codex", "exec", "--help"], env=child_env(), capture_output=True, text=True, timeout=15
    ).stdout
    for flag in ["--ephemeral", "--output-schema", "--skip-git-repo-check"]:
        if flag not in help_text:
            raise RuntimeError("Please update the Codex CLI. Missing option " + flag)
    return "--ignore-user-config" in help_text


def codex_plan(prompt, model, ignore_config, effort=None):
    with tempfile.TemporaryDirectory(prefix="arena-") as work:
        path = Path(work)
        schema, output = path / "plan.json", path / "answer.json"
        schema.write_text(json.dumps(SCHEMA))
        cmd = [
            "codex",
            "exec",
            "--ephemeral",
            "--json",
            "--sandbox",
            "read-only",
            "--skip-git-repo-check",
            "--output-schema",
            str(schema),
            "-o",
            str(output),
        ]
        if ignore_config:
            cmd.append("--ignore-user-config")
        if model:
            cmd.extend(["--model", model])
        if effort:
            cmd.extend(["-c", "model_reasoning_effort=" + json.dumps(effort)])
        cmd.append("-")
        proc = timing.run_client(
            cmd,
            input=prompt,
            text=True,
            cwd=work,
            env=child_env(),
            capture_output=True,
            timeout=300,
        )
        if proc.returncode or not output.is_file():
            # Never write an auth token, raw provider logs or environment to the match log.
            hint = "Check CLI sign-in, model availability, network and usage limits."
            if "usage limit" in proc.stderr.lower():
                hint = "The CLI reported a usage limit."
            raise RuntimeError(f"codex exec failed (exit {proc.returncode}). {hint}")
        return parse_plan(output.read_text()), model_report.metadata(proc.stdout)


def _agy(args, timeout=25):
    """Use a fresh working directory with no project files. Leave account control to agy."""
    with tempfile.TemporaryDirectory(prefix="arena-google-") as work:
        try:
            return timing.run_client(
                ["agy", *args],
                env=child_env(),
                cwd=work,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            raise RuntimeError(
                "Antigravity timed out. Check agy usage and your connection."
            ) from None


def _select_gemini(output):
    plain = re.sub(r"\x1b\[[0-9;]*[a-zA-Z]", "", output)
    available = re.findall(r"(?m)^[ \t*•>│✓]*(gemini-[a-zA-Z0-9._-]+)(?=\s|$)", plain)
    available = [m for m in available if "orchestrator" not in m]
    for model in PREFERRED_GEMINI:
        if model in available:
            return model
    if not available:
        raise RuntimeError(
            "Could not identify a Gemini model. Run agy models, then use --gemini-model with a listed Gemini slug."
        )
    return next((m for m in available if m.endswith("-low")), available[0])


def check_gemini(model=None, maximum=False):
    if not shutil.which("agy"):
        raise RuntimeError(
            "Install Antigravity with brew install --cask antigravity-cli, then run agy login."
        )
    help_info = _agy(["--help"])
    if any(
        flag not in help_info.stdout + help_info.stderr
        for flag in (
            "--settings",
            "--json-schema",
            "--print-timeout",
            "--no-server",
            "--sandbox",
            "--disable-slash-commands",
        )
    ):
        raise RuntimeError("Update Antigravity CLI with brew upgrade --cask antigravity-cli.")
    status = _agy(["login", "--status"])
    if status.returncode:
        raise RuntimeError(
            "Sign in with agy login and choose your personal Google plan. Check agy login --status. "
            "If previously configured for API use, check your Antigravity provider settings."
        )
    if model is not None:
        if not re.fullmatch(r"gemini-[a-zA-Z0-9._-]+", model):
            raise ValueError("Use a Gemini slug from agy models.")
        if not maximum:
            return model
    models = _agy(["models"])
    if models.returncode:
        raise RuntimeError("Could not list models. Check agy models and agy usage.")
    if maximum:
        from selection import gemini_max

        return gemini_max(models.stdout, model)
    return _select_gemini(models.stdout)


def gemini_plan(prompt, model):
    # Override paid overages only in this process, leaving the user's settings intact.
    args = [
        "--no-server",
        "--sandbox",
        "--disable-slash-commands",
        "--settings",
        '{"useG1Credits":false}',
        "--model",
        model,
        "--output-format",
        "json",
        "--json-schema",
        json.dumps(SCHEMA),
        "--print-timeout",
        "290s",
        "-p",
        prompt,
    ]
    result = _agy(args, timeout=300)
    try:
        envelope = json.loads(result.stdout)
    except json.JSONDecodeError:
        envelope = {}
    if not isinstance(envelope, dict):
        envelope = {}
    if result.returncode or envelope.get("status") != "SUCCESS":
        detail = (str(envelope.get("error", "")) + " " + result.stderr).lower()
        if any(
            s in detail for s in ("quota", "rate limit", "resource_exhausted", "429", "credits")
        ):
            hint = "Quota or capacity reached. Check agy usage and wait for quota to refresh."
        elif any(s in detail for s in ("auth", "sign in", "login", "not signed")):
            hint = "Run agy login and choose your personal plan."
        elif "model" in detail:
            hint = "Run agy models. For a new cup, select a listed Gemini model in models.toml. For fight.sh use --gemini-model."
        else:
            hint = "Check agy login --status, agy usage and your internet connection."
        raise RuntimeError("Antigravity could not supply a move. " + hint)
    raw = envelope.get("structured_output")
    if raw is None:
        raw = envelope.get("response")
    if isinstance(raw, dict):
        raw = json.dumps(raw)
    if not isinstance(raw, str):
        raise RuntimeError("Antigravity returned no structured plan.")
    usage = envelope.get("usage")
    if not isinstance(usage, dict):
        usage = {}
    return parse_plan(raw), model_report.metadata(envelope) | {
        k: usage[k]
        for k in (
            "input_tokens",
            "output_tokens",
            "thinking_tokens",
            "cache_read_tokens",
            "total_tokens",
        )
        if isinstance(usage.get(k), int)
    }

"""Capture explicit CLI model fields separately from selected settings. No raw transcripts."""

import csv
import io
import json
import re
from pathlib import Path

TEMPLATE = Path(__file__).with_name("Lineup-template.html")
IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_./:+ -]{0,89}")
MODELS = {
    "gpt-6.3-astra": "GPT-6.3 Astra",
    "claude-opus-5-6": "Opus 5.6",
    "grok-4.7": "Grok 4.7",
    "DeepSeek V4.1 Flash 1214": "DeepSeek V4.1 Flash 1214",
}
EFFORT = {"xhigh": "Extra High", "max": "Max", "medium": "Medium", "low": "Light", "high": "High"}
NAMES = {
    "chatgpt": "ChatGPT",
    "gemini": "Gemini",
    "claude": "Claude",
    "grok": "Grok",
    "perplexity": "Perplexity",
}


def clean(value):
    return value if isinstance(value, str) and IDENTIFIER.fullmatch(value) else ""


def metadata(raw):
    """Only take fields from response envelopes. Never try to identify models from move text."""
    if isinstance(raw, str) and raw.strip().startswith("{"):
        try:
            raw = json.loads(raw)
        except ValueError:
            pass
    if isinstance(raw, dict):
        events = [raw]
    else:
        events = []
        for line in (raw if isinstance(raw, str) else "").splitlines():
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                events.append(json.loads(line))
            except ValueError:
                continue
    ids = set()
    for e in events:
        if not isinstance(e, dict):
            continue
        if e.get("type") in (
            "error",
            "turn.failed",
            "item.started",
            "item.completed",
            "item.updated",
            "thread.started",
            "turn.started",
            "system",
            "init",
        ):
            continue
        if not (
            "result" in e
            or "usage" in e
            or "structured_output" in e
            or "modelUsage" in e
            or e.get("type") in ("turn.completed", "turn.usage", "result", "response.completed")
            or "response" in e
            or any(
                k in e for k in ("content", "output", "text", "answer", "message", "output_text")
            )
        ):
            continue
        for obj in [e, e.get("usage"), e.get("response"), e.get("data")]:
            if not isinstance(obj, dict):
                continue
            for key in ("model", "model_id", "modelId", "resolved_model", "resolvedModel"):
                val = obj.get(key)
                if isinstance(val, dict):
                    val = val.get("id") or val.get("name")
                if clean(val):
                    ids.add(val)
            for key in ("modelUsage", "model_usage"):
                if isinstance(obj.get(key), dict):
                    ids.update(k for k in obj[key] if clean(k))
    return {"reported_models": sorted(ids)} if ids else {}


def request(cfg):
    name = clean(cfg.get("id")) or "Account default"
    effort = clean(cfg.get("effort"))
    match = re.fullmatch(
        r"gemini-(?:4-)?(helium|hydrogen|neon|carbon)-(low|medium|high|xhigh)", name
    )
    if match:
        name = "Gemini " + match[1].title()
        if match[2] == "low":
            return name, "Low"
        effort = match[2]
    return MODELS.get(name, name), EFFORT.get(effort, effort) or (
        "Pinned model" if name.startswith("DeepSeek") else "Automatic"
    )


def rows(state):
    for game in state.get("games", []):
        for i, leg in enumerate(game["legs"], 1):
            for item in leg.get("model_turns", []):
                yield dict(
                    item,
                    match=game["id"],
                    fight=leg.get("fight", 1),
                    round=leg.get("round", i),
                    attempt=leg.get("attempt", 1),
                )


def publish(folder, models, stage, turns=(), games=None):
    from entrants import atomic

    if not models:
        return
    turns = list(turns)
    report = io.StringIO()
    table = csv.writer(report)
    table.writerow(
        [
            "stage",
            "match",
            "fight",
            "round",
            "attempt",
            "side",
            "turn",
            "player",
            "requested_model",
            "requested_effort",
            "CLI_model_fields",
            "response_seconds",
            "observed_game_seconds",
            "applied_game_seconds",
        ]
    )
    descriptions = []
    for name, client in NAMES.items():
        cfg = models[name]
        title, level = request(cfg)
        logs = [r for r in turns if r["player"] == name]
        encountered = set()
        count = 0
        for row in logs or [{}]:
            fields = sorted({v for v in row.get("reported_models", []) if clean(v)})
            encountered.update(fields)
            count += bool(fields)
            table.writerow(
                [
                    stage,
                    row.get("match", ""),
                    row.get("fight", ""),
                    row.get("round", ""),
                    row.get("attempt", ""),
                    row.get("side", ""),
                    row.get("turn", ""),
                    client,
                    clean(cfg.get("id")) or "account default",
                    clean(cfg.get("effort")) or ("in slug" if name == "gemini" else "default"),
                    " | ".join(fields) or ("not supplied" if row else "no turns"),
                    row.get("response_seconds", ""),
                    row.get("observed_at", ""),
                    row.get("applied_at", ""),
                ]
            )
        descriptions.append(
            dict(
                key=name,
                player=client,
                model=title,
                level=level,
                requested=clean(cfg.get("id")) or "account default",
                turns=len(logs),
                reported=count,
                ids=sorted(encountered),
            )
        )
    pairs = []
    for game in games or []:
        for i, leg in enumerate(game["legs"], 1):
            info = {}
            for name in leg["providers"]:
                fields = [
                    {v for v in m.get("reported_models", []) if clean(v)}
                    for m in leg.get("model_turns", [])
                    if m["player"] == name
                ]
                info[name] = dict(
                    turns=len(fields),
                    reported=sum(bool(f) for f in fields),
                    ids=sorted(set().union(*fields)),
                )
            pairs.append(
                {
                    "label": leg.get("label", game["id"] + " • " + str(i)),
                    "players": leg["providers"],
                    "info": info,
                    "code": leg.get("code", ""),
                    "scores": [
                        [
                            leg["before_" + key][game["players"].index(who)]
                            for who in leg["providers"]
                        ]
                        for key in ("fights", "rounds")
                        if "before_" + key in leg
                    ],
                }
            )
    data = dict(stage=stage, teams=descriptions, pairs=pairs)
    html = TEMPLATE.read_text(encoding="utf-8").replace(
        "/*LINEUP*/null", json.dumps(data).replace("<", r"\u003c")
    )
    atomic(folder / "Models.csv", report.getvalue())
    atomic(folder / "Lineup.html", html)

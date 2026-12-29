"""Read the signed-in CLIs' model lists without opening a game or requesting moves."""

import json
import re
import select
import subprocess
import tempfile
import time

import brains

EFFORTS = ("pro", "max", "xhigh", "high", "medium", "low", "minimal", "none")
GOOGLE = (
    "gemini-4-neon",
    "gemini-4-carbon",
    "gemini-4-argon",
    "gemini-helium",
    "gemini-4-hydrogen",
    "gemini-3.8-flash",
    "gemini-3.7-flash",
    "gemini-3.6-flash",
    "gemini-3.1-pro",
)


def catalog():
    with tempfile.TemporaryDirectory(prefix="arena-models-") as cwd:
        with subprocess.Popen(
            ["codex", "app-server", "--listen", "stdio://"],
            cwd=cwd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env=brains.child_env(),
            bufsize=0,
        ) as proc:
            try:
                pending = bytearray()
                deadline = time.monotonic() + 30

                def send(req):
                    proc.stdin.write((json.dumps(req) + "\n").encode())

                def ask(i, method, params):
                    send(dict(id=i, method=method, params=params))
                    while True:
                        while b"\n" not in pending:
                            if not select.select(
                                [proc.stdout], [], [], max(0, deadline - time.monotonic())
                            )[0]:
                                raise RuntimeError(
                                    "Codex model list timed out. Check codex login status."
                                )
                            block = proc.stdout.read(65536)
                            if not block:
                                raise RuntimeError(
                                    "Codex app-server ended. Check your CLI version."
                                )
                            pending.extend(block)
                        line, _, rest = pending.partition(b"\n")
                        pending[:] = rest
                        msg = json.loads(line)
                        if msg.get("id") == i:
                            if "error" in msg:
                                raise RuntimeError(
                                    "Codex could not list models. Check login and CLI version."
                                )
                            return msg["result"]

                ask(
                    1,
                    "initialize",
                    {
                        "clientInfo": {
                            "name": "fightarena",
                            "title": "Fight Arena",
                            "version": "1.0",
                        }
                    },
                )
                send({"method": "initialized"})
                return ask(2, "model/list", {"includeHidden": False, "limit": 100})["data"]
            finally:
                proc.terminate()
                try:
                    proc.wait(3)
                except subprocess.TimeoutExpired:
                    proc.kill()


def codex_max(rows, requested=None):
    picks = []
    for row in rows:
        model = row.get("model", "")
        match = re.fullmatch(r"gpt-(\d+)(?:\.(\d+))?(?:-(astra|sol|terra|luna))?", model)
        if requested and model != requested:
            continue
        if not requested and not match:
            continue
        levels = {x["reasoningEffort"] for x in row.get("supportedReasoningEfforts", [])}
        effort = next((e for e in EFFORTS if e in levels), None)
        if effort:
            rank = (
                (
                    int(match[1]),
                    {"astra": 4, "sol": 3, None: 2, "terra": 1, "luna": 0}[match[3]],
                    int(match[2] or 0),
                )
                if match
                else (0, 0, 0)
            )
            picks.append((rank, model, effort))
    if not picks:
        raise RuntimeError(
            "No matching Codex model/effort. Check /model in Codex and pass --codex-model with an available ID."
        )
    return max(picks)[1:]


def gemini_max(output, requested=None):
    cleaned = re.sub(r"\x1b\[[0-9;]*[a-zA-Z]", "", output)
    ids = set(re.findall(r"(?m)^[ \t*•>│✓]*(gemini-[a-zA-Z0-9._-]+)(?=\s|$)", cleaned))
    for base in [requested] if requested else GOOGLE:
        for level in ("max", "xhigh", "high", "medium", "low"):
            if base + "-" + level in ids:
                return base + "-" + level
        if requested and requested in ids:
            return requested
    raise RuntimeError(
        "No matching Gemini model. Check agy models and use --gemini-model with a listed Gemini slug."
    )

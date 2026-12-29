"""Offline checks for live-only routing, account caps and tournament integrity."""

import contextlib
import io
import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import brains
import cup
import entrants as E
import tactics

RAW = json.dumps(tactics.demo(0))


def leg(players, hp):
    return dict(
        providers=players,
        characters=["ZEN", "GARNET"],
        hp=hp,
        log="match",
        plans=[1, 1],
        elapsed_frames=120,
    )


class Clients(unittest.TestCase):
    def test_exact_five(self):
        names = {"chatgpt", "gemini", "claude", "grok", "perplexity"}
        self.assertEqual(set(E.NAMES), names)
        for preset in ("standard", "max"):
            self.assertEqual(set(E.preset(preset)), names)
        self.assertEqual(cup.arguments([]).action, "check")
        self.assertEqual(cup.arguments(["live", "--max"]).preset, "max")
        self.assertEqual(cup.arguments(["live"]).mode, "live")

    def test_guardrails(self):
        with patch.dict(
            os.environ,
            {
                k: "fixture77"
                for k in (
                    "GEMINI_API_KEY",
                    "ANTHROPIC_API_KEY",
                    "OPENAI_API_KEY",
                    "XAI_API_KEY",
                    "PERPLEXITY_API_KEY",
                )
            },
        ):
            self.assertNotIn("fixture77", brains.child_env().values())
        with self.assertRaises(ValueError):
            E.decision("missing", "prompt", {"id": "x"})
        for obj in ["hello", RAW * 2, "{}", RAW.replace("guard", "other")]:
            with self.assertRaises(ValueError):
                E.decode(obj)
        self.assertEqual(E.decode(RAW), tactics.demo(0))

    def test_cli_commands(self):
        def fake(cmd, timeout=300):
            if cmd[0] == "claude":
                self.assertEqual(cmd[cmd.index("--model") + 1], "claude-opus-5-6")
                self.assertEqual(cmd[cmd.index("--effort") + 1], "max")
                self.assertIn("--no-session-persistence", cmd)
            if cmd[0] == "grok":
                self.assertEqual(cmd[cmd.index("--model") + 1], "grok-4.7")
                self.assertEqual(cmd[cmd.index("--effort") + 1], "medium")
                self.assertIn("read-only", cmd)
            if cmd[0] == "perplexity":
                self.assertEqual(cmd[cmd.index("--model") + 1], "DeepSeek V4.1 Flash 1214")
                self.assertNotIn("--effort", cmd)
                self.assertIn("cloud", cmd)
                self.assertIn("--non-interactive", cmd)
                Path(cmd[cmd.index("--output-last-message") + 1]).write_text(RAW)
            return RAW

        with patch.object(E, "cli", side_effect=fake):
            for name in ("claude", "grok", "perplexity"):
                cfg = {
                    "claude": {"model": "claude-opus-5-6", "effort": "max"},
                    "grok": {"model": "grok-4.7", "effort": "medium"},
                    "perplexity": {"model": "DeepSeek V4.1 Flash 1214"},
                }[name]
                self.assertEqual(
                    E.decision(name, "test", {"id": cfg["model"], "effort": cfg.get("effort")})[0],
                    tactics.demo(0),
                )

    def test_perplexity_mode(self):
        self.assertEqual(E.computer_ultra({"modes": [{"name": "Ultra", "slug": "ultra"}]}), "ultra")
        self.assertEqual(E.computer_ultra({"modes": ["light", "ultra"]}), "ultra")
        for missing in [{}, {"models": [{"efforts": ["ultra"]}]}, {"modes": ["low"]}]:
            with self.assertRaises(RuntimeError):
                E.computer_ultra(missing)

    def test_capped_codex_effort(self):
        cfg = dict(E.preset("max")["chatgpt"], effort="best")
        for top in ("medium", "pro"):
            rows = [
                dict(
                    model=cfg["model"],
                    supportedReasoningEfforts=[
                        {"reasoningEffort": "low"},
                        {"reasoningEffort": top},
                    ],
                )
            ]
            with (
                patch.object(brains, "check_codex", return_value=True),
                patch.object(E.selection, "catalog", return_value=rows),
            ):
                self.assertEqual(E.resolve("chatgpt", cfg)["effort"], top)
                with self.assertRaises(RuntimeError):
                    E.resolve("chatgpt", dict(cfg, effort="unavailable"))

    def test_check_does_not_play(self):
        with (
            patch.object(cup.model_report, "publish"),
            patch.object(cup, "bracket"),
            patch.object(E, "resolve", return_value=dict(id="fixture", effort="medium")),
            patch.object(E, "decision") as provider,
        ):
            cup.main(["check", "--max"])
            provider.assert_not_called()

    def test_one_request_each(self):
        with (
            patch.object(cup.model_report, "publish"),
            patch.object(cup, "bracket"),
            patch.object(E, "resolve", return_value=dict(id="fixture", effort="medium")),
            patch.object(E, "decision", return_value=(tactics.demo(0), {})) as provider,
        ):
            cup.main(["test", "--max"])
            self.assertEqual([x.args[0] for x in provider.call_args_list], list(E.NAMES))

    def test_no_bot_substitution(self):
        state = {"you": {"character": "ZEN"}, "opponent": {"character": "GARNET"}}
        stop = threading.Event()
        with (
            patch.object(E, "decision", side_effect=RuntimeError("quota")),
            patch.object(brains, "local_plan") as local,
        ):
            with self.assertRaisesRegex(RuntimeError, "quota"):
                E.decide("claude", state, {"mode": "live", "models": {"claude": {}}}, stop)
            self.assertTrue(stop.is_set())
            local.assert_not_called()


class ModelReports(unittest.TestCase):
    def test_only_response_fields(self):
        meta = cup.model_report.metadata
        self.assertEqual(meta('{"type":"item.completed","model":"fake"}'), {})
        self.assertEqual(meta(RAW), {})
        self.assertEqual(meta({"result": '{"model":"fake"}', "api_key": "fixture"}), {})
        self.assertEqual(meta({"model": "<script>", "usage": {}}), {})
        self.assertEqual(
            meta('{"type":"turn.usage","data":{"modelId":"cli-model"}}')["reported_models"],
            ["cli-model"],
        )
        self.assertEqual(meta({"type": "turn.completed", "usage": {"input_tokens": 100}}), {})
        self.assertEqual(meta({"model": "reported", "text": "ok"})["reported_models"], ["reported"])

    def test_usage_envelope(self):
        moves, info = E.unpack(
            json.dumps({"result": RAW, "modelUsage": {"model-A": {}, "model-B": {}}})
        )
        self.assertEqual(moves, tactics.demo(0))
        self.assertEqual(info, dict(reported_models=["model-A", "model-B"]))
        with self.assertRaises(ValueError):
            E.unpack(json.dumps({"result": RAW, "is_error": True}))

    def test_offline_preview(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(cup, "ROOT", Path(folder)),
            patch.object(E, "preflight") as cli,
        ):
            cup.main(["lineup", "--max"])
            cli.assert_not_called()
            dest = Path(folder) / "previews" / "lineup-max"
            self.assertEqual((dest / "Models.csv").read_text().count("no turns"), 5)
            self.assertNotIn("/*LINEUP*/null", (dest / "Lineup.html").read_text())

    def test_split_columns(self):
        import csv

        models = {
            k: dict(id=v["model"], effort=v.get("effort")) for k, v in E.preset("max").items()
        }
        turns = [
            dict(
                player="grok",
                turn=1,
                side=1,
                reported_models=["returned-id"],
                response_seconds=1.5,
                observed_at=2,
                applied_at=3.5,
            ),
            dict(player="perplexity", turn=1, side=2),
        ]
        games = [dict(id="P", legs=[dict(providers=["grok", "perplexity"], model_turns=turns)])]
        with tempfile.TemporaryDirectory() as folder:
            dest = Path(folder)
            cup.model_report.publish(
                dest, models, "live", cup.model_report.rows({"games": games}), games
            )
            with (dest / "Models.csv").open() as f:
                rows = list(csv.DictReader(f))
            self.assertEqual(rows[3]["requested_model"], models["grok"]["id"])
            self.assertEqual(rows[3]["CLI_model_fields"], "returned-id")
            self.assertEqual(rows[4]["CLI_model_fields"], "not supplied")
            self.assertEqual(rows[4]["match"], "P")
            self.assertEqual(rows[3]["response_seconds"], "1.5")
            self.assertEqual(rows[3]["observed_game_seconds"], "2")
            self.assertEqual(rows[3]["applied_game_seconds"], "3.5")

    def test_bracket_public_fields(self):
        game = cup.new_games()[0]
        record = leg(["grok", "perplexity"], [300, 350])
        record["model_turns"] = [
            dict(player="grok", reported_models=["returned-id"], auth="hidden-credential"),
            dict(player="grok", reported_models=[]),
        ]
        game["legs"].append(record)
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            cup.bracket(
                d,
                "live",
                {"grok": dict(id="grok-4.7", effort="medium", auth="hidden-credential")},
                [game],
            )
            raw = (d / "Bracket.html").read_text().split("const initial=", 1)[1].split(";")[0]
            self.assertNotIn("hidden-credential", raw)
            dta = json.loads(raw)
            self.assertEqual(dta["models"]["grok"]["id"], "grok-4.7")
            self.assertEqual(
                dta["games"][0]["reports"]["grok"],
                {"ids": ["returned-id"], "reported": 1, "turns": 2},
            )

    def test_codex_solo_report(self):
        cfg = dict(model="gpt-6.3-astra", effort="medium")
        rows = [
            dict(
                model=cfg["model"],
                supportedReasoningEfforts=[
                    {"reasoningEffort": "medium"},
                    {"reasoningEffort": "ultra"},
                ],
            )
        ]
        with (
            patch.object(E, "preset", return_value={"chatgpt": cfg}),
            patch.object(brains, "check_codex"),
            patch.object(E.selection, "catalog", return_value=rows),
            patch.object(E, "decision") as decide,
            contextlib.redirect_stdout(io.StringIO()) as capture,
        ):
            cup.main(["codex", "--max"])
            self.assertIn("ultra", capture.getvalue())
            self.assertIn("solo level listed for it is medium", capture.getvalue())
            decide.assert_not_called()


class Tournament(unittest.TestCase):
    def setUp(self):
        self.conf = cup.settings(cup.arguments(["demo", "--series", "--responsive"]))
        self.game = cup.new_games()[0]
        self.game["reverse_final"] = True

    @staticmethod
    def trial(plan, hp, frames=3600):
        return dict(
            providers=plan["providers"],
            characters=plan["characters"],
            hp=hp,
            log="match",
            plans=[1, 1],
            elapsed_frames=frames,
        )

    def play(self, index):
        g = self.game
        plan = cup.next_round(g, self.conf)
        hp = [100, 100]
        if index is not None:
            hp[plan["providers"].index(g["players"][index])] = 101
        return cup.record(g, self.trial(plan, hp), plan)

    def test_rounds_can_decide_two_to_one(self):
        self.play(0)
        self.play(1)
        self.assertEqual(self.game["scores"], [0, 0])
        last = self.play(1)
        self.assertEqual(last["round"], 3)
        self.assertEqual(self.game["scores"], [0, 1])
        self.assertEqual(self.game["rounds"], [0, 0])

    def test_four_round_sweep_and_swaps(self):
        logs = [self.play(0) for _ in range(4)]
        self.assertEqual(logs[0]["providers"], logs[2]["providers"][::-1])
        self.assertEqual(logs[0]["characters"], logs[2]["characters"])
        self.assertEqual([x["fight"] for x in logs], [1, 1, 2, 2])
        self.assertEqual(self.game["scores"], [2, 0])
        self.assertEqual(self.game["winner"], "grok")
        with self.assertRaises(ValueError):
            cup.next_round(self.game, self.conf)

    def test_nine_round_decider(self):
        logs = [self.play(i) for i in [0, 1, 0, 1, 0, 1, 0, 1]]
        self.assertIsNone(self.game["winner"])
        self.assertEqual(self.game["scores"], [1, 1])
        self.assertEqual(self.game["rounds"], [1, 1])
        last = self.play(1)
        self.assertEqual(last["code"], "P-F3-R3")
        self.assertEqual(last["characters"], ["LUD", "NEZ"])
        self.assertEqual(self.game["history"], [[2, 1], [1, 2], [1, 2]])
        self.assertEqual(self.game["scores"], [1, 2])
        self.assertEqual(self.game["winner"], "perplexity")
        self.assertEqual(logs[-1]["providers"], last["providers"])

    def test_draw_changes_no_score(self):
        self.assertEqual(self.play(None)["method"], "DRAW")
        nxt = cup.next_round(self.game, self.conf)
        self.assertEqual(nxt["code"], "P-F1-R1-A2")
        self.assertIsNone(cup.record(self.game, self.trial(nxt, [-10, -1], 800), nxt)["winner"])
        self.assertEqual(self.game["rounds"], [0, 0])
        self.assertEqual(self.game["scores"], [0, 0])
        self.assertEqual(self.play(1)["attempt"], 3)
        self.assertEqual(self.play(1)["attempt"], 1)

    def test_no_hp_aggregation(self):
        for hp in [[400, 0], [0, 1], [0, 1], [0, 400], [1, 0], [1, 0]]:
            plan = cup.next_round(self.game, self.conf)
            cup.record(self.game, self.trial(plan, hp, 1100), plan)
        self.assertEqual(self.game["winner"], "perplexity")
        self.assertEqual(self.game["history"], [[1, 2], [1, 2]])

    def test_incomplete_round(self):
        plan = cup.next_round(self.game, self.conf)
        with self.assertRaises(ValueError):
            cup.record(self.game, self.trial(plan, [100, 50], 500), plan)
        self.assertEqual(self.game["legs"], [])

    def test_bracket(self):
        games = cup.new_games()
        games[0]["winner"] = "grok"
        cup.advance(games)
        self.assertEqual(games[1]["players"], ["chatgpt", "grok"])
        self.assertEqual(games[2]["players"], ["gemini", "claude"])
        games[1]["winner"] = "grok"
        games[2]["winner"] = "claude"
        cup.advance(games)
        self.assertEqual(games[3]["players"], ["grok", "claude"])

    def sweep(self, a, opts, g, plan, folder):
        score = [1, 1]
        score[plan["providers"].index(g["players"][0])] = 350
        return self.trial(plan, score)

    def test_resume_and_limits(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(cup, "play", side_effect=self.sweep) as play,
        ):
            folder = Path(tmp)
            for args, calls in [
                (["--one-round"], 1),
                (["--one-fight"], 2),
                (["--one"], 4),
                ([], 16),
                ([], 16),
            ]:
                cup.tournament(cup.arguments(["demo", "--series"] + args), folder)
                self.assertEqual(play.call_count, calls)
            state = json.loads((folder / "results.json").read_text())
            self.assertEqual(state["games"][-1]["winner"], "chatgpt")
            self.assertTrue((folder / "F.html").exists())
            self.assertIn("P-F2-R1", (folder / "Results.txt").read_text())
            self.assertIn("Fight 2  /  Round 1", (folder / "Results.txt").read_text())
            self.assertIn("score.js", (folder / "Scoreboard.html").read_text())
            with self.assertRaises(RuntimeError):
                cup.tournament(cup.arguments(["demo", "--turns", "4"]), folder)

    def test_pause_resume(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)

            def interrupted(a, opts, g, plan, folder):
                if plan["round"] == 2:
                    raise RuntimeError("quota")
                return self.sweep(a, opts, g, plan, folder)

            with patch.object(cup, "play", side_effect=interrupted):
                with self.assertRaisesRegex(RuntimeError, "quota"):
                    cup.tournament(cup.arguments(["demo", "--series"]), d)
            self.assertEqual(
                len(json.loads((d / "results.json").read_text())["games"][0]["legs"]), 1
            )
            with patch.object(cup, "play", side_effect=self.sweep) as fn:
                cup.tournament(cup.arguments(["demo", "--series", "--one-fight"]), d)
                self.assertEqual(fn.call_count, 1)
                self.assertEqual(fn.call_args.args[3]["round"], 2)

    def test_draw_pause(self):
        def draw(a, opts, g, plan, folder):
            return self.trial(plan, [200, 200])

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(cup, "play", side_effect=draw) as fn,
        ):
            d = Path(tmp)
            cup.tournament(cup.arguments(["demo", "--series"]), d)
            self.assertEqual(fn.call_count, 3)
            g = json.loads((d / "results.json").read_text())["games"][0]
            self.assertIsNone(g["winner"])
            self.assertEqual(g["rounds"], [0, 0])

    def test_no_playback_actions(self):
        for arg in ("reel", "replay"):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                cup.arguments([arg])


class SingleRound(unittest.TestCase):
    def config(self):
        return cup.settings(cup.arguments(["demo"]))

    def test_default_budget(self):
        config = self.config()
        self.assertEqual(config["scoring"], "single")
        self.assertEqual(config["turns"] * brains.TURN_FRAMES, 3600)
        self.assertEqual(config["refresh_frames"], 120)
        self.assertEqual(
            4 * 2 * config["turns"] * brains.TURN_FRAMES // config["refresh_frames"] + 5, 245
        )
        self.assertEqual(
            cup.settings(cup.arguments(["demo", "--responsive"]))["refresh_frames"], 120
        )

    def test_first_ko_advances(self):
        g = cup.new_games()[0]
        g["reverse_final"] = True
        p = cup.next_round(g, self.config())
        self.assertEqual(p["providers"], ["perplexity", "grok"])
        r = cup.record(g, Tournament.trial(p, [0, 80], 130), p)
        self.assertTrue(r["advanced"])
        self.assertEqual(g["winner"], "grok")
        self.assertEqual(g["scores"], [1, 0])
        self.assertEqual(g["method"], "KO")
        self.assertRaises(ValueError, cup.next_round, g, self.config())

    def test_draw_then_timeout(self):
        g = cup.new_games()[0]
        for hp in ([0, 0], [340, 340], [185, 186]):
            p = cup.next_round(g, self.config())
            cup.record(g, Tournament.trial(p, hp), p)
        self.assertEqual(p["attempt"], 3)
        self.assertEqual(g["winner"], p["providers"][1])
        self.assertEqual(g["method"], "TIME")

    def test_preflight_bad_reply_stops_before_match(self):
        models = {n: {"id": n} for n in E.NAMES}

        def decision(name, prompt, cfg):
            if name == "grok":
                raise ValueError("invalid test plan")
            return tactics.demo(0), {}

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(E, "preflight", return_value=models),
            patch.object(E, "decision", side_effect=decision) as client,
            patch.object(cup, "play") as run,
        ):
            folder = Path(tmp)
            with self.assertRaisesRegex(RuntimeError, "grok"):
                cup.tournament(cup.arguments(["live"]), folder)
            self.assertEqual(client.call_count, 5)
            run.assert_not_called()
            self.assertFalse((folder / "results.json").exists())

    def test_four_matches_and_no_extra_completed_calls(self):
        models = {n: {"id": n} for n in E.NAMES}

        def win(a, opts, g, p, folder):
            return Tournament.trial(p, [60, 0], 200)

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(E, "preflight", return_value=models) as auth,
            patch.object(E, "decision", return_value=(tactics.demo(0), {})) as client,
            patch.object(cup, "play", side_effect=win) as run,
        ):
            folder = Path(tmp)
            cup.tournament(cup.arguments(["live"]), folder)
            cup.tournament(cup.arguments(["live"]), folder)
            self.assertEqual(run.call_count, 4)
            self.assertEqual(client.call_count, 5)
            auth.assert_called_once()
            self.assertTrue((folder / "preflight" / "Models.csv").exists())
            d = json.loads((folder / "results.json").read_text())
            rounds = [leg for g in d["games"] for leg in g["legs"]]
            self.assertEqual(len(rounds), 4)
            self.assertEqual([x["stage"] for x in rounds], ["P", "S1", "S2", "F"])
            self.assertIn("Match 4 of 4", (folder / "Results.txt").read_text())

    def test_thinking_status(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            emit = cup.broadcast.DecisionStatus(d, ["grok", "chatgpt"])
            emit(1, 10, "grok")
            self.assertIn("Grok + ChatGPT", (d / "show.js").read_text())
            emit(1, 10, "grok", True)
            self.assertIn("Waiting for ChatGPT", (d / "show.js").read_text())
            emit(1, 10, "chatgpt", True)
            self.assertNotIn("Waiting", (d / "show.js").read_text())

    def test_rehearsal_varies_after_draw(self):
        for name in E.NAMES:

            def fixture(n):
                return E.decide(name, {}, dict(mode="demo", attempt=n), threading.Event())[0]

            self.assertNotEqual(fixture(1), fixture(2))
            self.assertNotEqual(fixture(2), fixture(3))

    def test_live_window_leaves_only_results(self):
        from types import SimpleNamespace

        g = cup.new_games()[0]
        p = cup.next_round(g, self.config())
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            env = {}
            cup.broadcast.prepare(d, False)
            self.assertNotIn("<video", (d / "Watch.html").read_text())
            opts = SimpleNamespace(viewer=(d, p), cup={"models": {}})
            cup.broadcast.start(opts, env)
            self.assertEqual(env["CUP_PACE"], "yes")
            # /var and /private/var may refer to the same temp folder on macOS.
            preview = Path(env["CUP_PREVIEW"])
            self.assertTrue(preview.is_absolute())
            self.assertEqual(preview.resolve(), (d / "current.jpg").resolve())
            opts.on_input(2, "high_kick")
            self.assertIn("high kick", (d / "show.js").read_text())
            (d / "current.jpg").touch()
            leg = cup.record(g, Tournament.trial(p, [0, 80], 130), p)
            cup.broadcast.result(d, leg, {})
            self.assertFalse((d / "current.jpg").exists())
            self.assertEqual({f.name for f in d.iterdir()}, {"Watch.html", "show.js"})
            self.assertIn("Advances", (d / "show.js").read_text())
            self.assertNotIn("replay", leg)

    def test_preview_in_linked_temp_dir(self):
        from types import SimpleNamespace

        p = cup.next_round(cup.new_games()[0], self.config())
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            real = root / "private" / "var"
            real.mkdir(parents=True)
            alias = root / "var"
            alias.symlink_to(real, target_is_directory=True)
            env = {}
            cup.broadcast.start(
                SimpleNamespace(viewer=(alias, p), cup={"models": {}}, intro=0), env
            )
            self.assertEqual(Path(env["CUP_PREVIEW"]), real.resolve() / "current.jpg")
            self.assertTrue((real / "show.js").exists())

    def test_intro_before_game_requests(self):
        args = cup.arguments(["demo", "--no-window"])
        self.assertEqual(args.intro, 6)
        self.assertEqual(cup.arena.arguments([]).intro, 6)
        self.assertEqual(cup.settings(args), cup.settings(cup.arguments(["demo", "--intro", "9"])))
        for secs in ("-1", "61", "4.1"):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                cup.arguments(["demo", "--intro", secs])
        for seconds in (6, 9, 0):
            with tempfile.TemporaryDirectory() as tmp:
                folder = Path(tmp)
                g = cup.new_games()[0]
                plan = cup.next_round(g, self.config())
                args.viewer = True
                args.intro = seconds

                def run(o):
                    cup.broadcast.start(o, {})

                def read_card(delay):
                    raw = (folder / "show.js").read_text()
                    card = json.loads(raw.removeprefix("window.present(").removesuffix(");"))
                    self.assertEqual(card["intro"], seconds)
                    self.assertEqual(card["limit"], 60)
                    self.assertEqual(
                        [x["name"] for x in card["players"]],
                        [E.NAMES[x] for x in plan["providers"]],
                    )
                    self.assertTrue(all(x["model"] == "Local script" for x in card["players"]))

                with (
                    patch.object(cup.arena, "run", side_effect=run),
                    patch("broadcast.time.sleep", side_effect=read_card) as sleep,
                    patch.object(E, "decision") as decide,
                ):
                    cup.play(args, dict(self.config(), models={}), g, plan, folder)
                    if seconds:
                        sleep.assert_called_once_with(seconds)
                    else:
                        sleep.assert_not_called()
                    decide.assert_not_called()

    def test_direct_camera(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(cup.broadcast, "prepare"):
            d = Path(tmp)
            o = cup.arena.arguments(["codex", "codex", "--intro", "0"])
            o.codex_model = "gpt-example"
            o.effort = "medium"
            feed = cup.broadcast.duel(o, d, ["codex", "codex"])
            cup.broadcast.start(o, {}, feed)
            feed(1, 4, 1, True)
            self.assertIn("Waiting for P2 ChatGPT", (d / "show.js").read_text())
            cup.broadcast.end_duel(feed, 0, "KO", [12, 0], 100)
            self.assertIn("P1 ChatGPT", (d / "show.js").read_text())

    def test_watch_does_not_invoke_clients(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(cup, "ROOT", Path(tmp)),
            patch.object(cup.broadcast, "prepare"),
            patch.object(E, "preflight") as client,
            patch.object(E, "test_turn") as test,
        ):
            cup.main(["watch", "--no-window"])
            client.assert_not_called()
            test.assert_not_called()


class LiveTiming(unittest.TestCase):
    def test_explicit_interval_and_resume_guard(self):
        def config(*args):
            return cup.settings(cup.arguments(["live", *args]))

        self.assertEqual(config("--realtime")["refresh_frames"], 120)
        self.assertTrue(config("--realtime")["realtime"])
        self.assertEqual(config("--responsive"), config("--interval", "2"))
        self.assertNotEqual(config("--responsive"), config("--realtime"))
        self.assertEqual(config("--realtime", "--interval", "1")["refresh_frames"], 60)
        self.assertEqual(config("--interval", "5")["refresh_frames"], 300)
        self.assertEqual(config("--interval", "2"), config())
        for flags in [
            ["--interval", "0"],
            ["--interval", "2.5"],
            ["--interval", "61"],
            ["--responsive", "--interval", "5"],
        ]:
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                config(*flags)

    def test_background_pair_fairness_and_limit(self):
        from concurrent.futures import Future

        from timing import Realtime

        pair = Realtime(120, threading.Event())
        self.addCleanup(pair.close)
        answers = [Future() for _ in range(4)]
        sent = []

        def update(t, i):
            def start():
                sent.append((t, i))
                return lambda: 1

            return pair.step(t, i, start)

        with patch.object(pair.pool, "submit", side_effect=answers):
            for t in range(1, 121):
                self.assertEqual([update(t, 1), update(t, 2)], [None, None])
            answers[0].set_result("A")
            for t in range(121, 430):
                self.assertEqual([update(t, 2), update(t, 1)], [None, None])
            self.assertEqual(sent, [(120, 1), (120, 2)])
            self.assertIsNone(update(430, 1))
            answers[1].set_result("B")
            self.assertIsNone(update(430, 2))  # arrived during this frame
            self.assertEqual([update(431, 2), update(431, 1)], ["B", "A"])
            self.assertEqual([update(432, 1), update(432, 2)], [None, None])
            self.assertEqual(sent, [(120, 1), (120, 2), (432, 1), (432, 2)])
            answers[3].set_exception(RuntimeError("quota"))
            with self.assertRaisesRegex(RuntimeError, "quota"):
                update(433, 2)

    def test_minimum_interval_and_both_frame_numbers(self):
        from concurrent.futures import Future

        from timing import Realtime

        pair = Realtime(60, threading.Event())
        self.addCleanup(pair.close)

        def fast(fn):
            f = Future()
            f.set_result(fn())
            return f

        frames = [[], []]
        with patch.object(pair.pool, "submit", side_effect=fast):
            for frame in range(1, 3600):
                for i in [1, 2]:
                    if pair.step(frame, i, lambda: lambda: True):
                        frames[i - 1].append(frame)
        self.assertEqual(frames[0], list(range(61, 3600, 60)))
        self.assertEqual(frames[1], frames[0])

    def test_realtime_overlay(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            emit = cup.broadcast.DecisionStatus(d, ["grok", "chatgpt"], True)
            emit(1, 30, "grok")
            self.assertIn("Waiting", (d / "show.js").read_text())
            emit(2, 30, "grok")
            self.assertIn("Updating in play", (d / "show.js").read_text())
            for who in ("grok", "chatgpt"):
                emit(2, 30, who, True)
            self.assertIn("In play", (d / "show.js").read_text())

    def test_stopped_clients_and_keyboard_input(self):
        import sys
        import time

        import timing

        stop = threading.Event()
        token = timing.round_stop.set(stop)
        self.addCleanup(timing.round_stop.reset, token)
        result = timing.run_client(
            [sys.executable, "-c", "import sys,time; time.sleep(.17); print(sys.stdin.read())"],
            input="hi",
            text=True,
            capture_output=True,
            timeout=5,
        )
        self.assertEqual(result.stdout.strip(), "hi")
        t0 = time.monotonic()
        timer = threading.Timer(0.18, stop.set)
        timer.start()
        self.addCleanup(timer.cancel)
        with self.assertRaisesRegex(RuntimeError, "Round ended"):
            timing.run_client(
                [sys.executable, "-c", "import time; time.sleep(20)"],
                timeout=30,
                text=True,
                capture_output=True,
            )
        self.assertLess(time.monotonic() - t0, 4)
        with patch("timing.subprocess.Popen") as spawn:
            with self.assertRaisesRegex(RuntimeError, "before"):
                timing.run_client(["foo"], timeout=1)
            spawn.assert_not_called()


def setUpModule():
    output = contextlib.redirect_stdout(io.StringIO())
    output.__enter__()
    unittest.addModuleCleanup(output.__exit__, None, None, None)


if __name__ == "__main__":
    unittest.main()

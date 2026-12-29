"""Offline tests. No real model credentials, Codex runs or Google requests."""

import errno
import json
import os
import subprocess
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from pyftg import FrameData
from pyftg.models.character_data import CharacterData

import arena
import brains
import selection
import tactics
from fighter import observation

RAW = json.dumps(tactics.demo(0))


class StartupPorts(unittest.TestCase):
    def test_exact_address(self):
        with patch("arena.socket.socket") as socket:
            sock = socket.return_value.__enter__.return_value
            sock.getsockname.return_value = ("127.0.0.1", 31415)
            self.assertEqual(arena.choose_port(31415, True), 31415)
            sock.bind.assert_called_once_with(("127.0.0.1", 31415))
            sock.setsockopt.assert_not_called()
            sock.listen.assert_called_once()

    def test_bind_error_even_with_waiting_message(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp, patch("arena.time.sleep") as sleep:
            log = Path(tmp) / "engine.log"
            log.write_text(
                "java.net.BindException: Address already in use\n"
                "INFO: Fail to start gRPC server\nINFO: Waiting to launch a game\n"
            )
            proc = MagicMock()
            proc.poll.return_value = None
            with self.assertRaises(arena.PortInUse):
                arena.wait_ready(proc, log)
            sleep.assert_not_called()

    def test_no_retry_on_other_server_errors(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp, patch("arena.time.sleep") as sleep:
            log = Path(tmp) / "engine.log"
            log.write_text(
                "java.net.BindException: Permission denied\n"
                "INFO: Fail to start gRPC server\nINFO: Waiting to launch a game\n"
            )
            proc = MagicMock()
            proc.poll.return_value = None
            with self.assertRaisesRegex(RuntimeError, "Permission denied"):
                arena.wait_ready(proc, log)
            sleep.assert_not_called()

    def test_recover_race_preserving_log(self):
        import tempfile

        first, second = MagicMock(), MagicMock()
        first.poll.return_value = second.poll.return_value = None
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch("arena.subprocess.Popen", side_effect=[first, second]) as popen,
            patch("arena.choose_port", return_value=50333),
            patch("builtins.print"),
        ):
            folder = Path(tmp)
            log = folder / "engine.log"
            opts = arena.arguments([])
            opts.viewer = True
            with patch("arena.wait_ready", side_effect=[arena.PortInUse(), None]):
                self.assertIs(arena.start_engine(opts, {}, log), second)
            first.terminate.assert_called_once()
            second.terminate.assert_not_called()
            self.assertEqual(opts.port, 50333)
            self.assertIn("50333", popen.call_args.args[0])
            self.assertTrue(log.exists())
            self.assertTrue((folder / "startup-1-port-31415" / "engine.log").exists())

    def test_strict_or_unrelated_failure_stops(self):
        import tempfile

        for args, error, expected in [
            (["--port", "31416"], arena.PortInUse(), "Omit --port"),
            ([], RuntimeError("java error"), "java error"),
        ]:
            with (
                tempfile.TemporaryDirectory() as tmp,
                patch("arena.subprocess.Popen") as popen,
                patch("arena.wait_ready", side_effect=error),
                patch("builtins.print"),
            ):
                popen.return_value.poll.return_value = None
                with self.assertRaisesRegex(RuntimeError, expected):
                    arena.start_engine(arena.arguments(args), {}, Path(tmp) / "engine.log")
                self.assertEqual(popen.call_count, 1)
                popen.return_value.terminate.assert_called_once()

    def test_bounded_retries(self):
        import tempfile

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch("arena.subprocess.Popen") as popen,
            patch("arena.choose_port", return_value=51010),
            patch("arena.wait_ready", side_effect=arena.PortInUse()),
            patch("builtins.print"),
        ):
            popen.return_value.poll.return_value = None
            with self.assertRaisesRegex(RuntimeError, "Four local ports"):
                arena.start_engine(arena.arguments([]), {}, Path(tmp) / "engine.log")
            self.assertEqual(popen.call_count, 4)
            self.assertEqual(popen.return_value.terminate.call_count, 4)


class Tests(unittest.TestCase):
    def test_max_codex(self):
        rows = [
            dict(model=m, supportedReasoningEfforts=[{"reasoningEffort": e} for e in levels])
            for m, levels in [
                ("gpt-6.2-sol", ["ultra", "max"]),
                ("gpt-6.3-astra", ["low", "medium"]),
            ]
        ]
        self.assertEqual(selection.codex_max(rows), ("gpt-6.3-astra", "medium"))
        self.assertEqual(selection.codex_max(rows, "gpt-6.2-sol"), ("gpt-6.2-sol", "max"))

    def test_max_google(self):
        models = "gemini-helium-low\ngemini-helium-xhigh"
        self.assertEqual(selection.gemini_max(models), "gemini-helium-xhigh")
        self.assertEqual(
            selection.gemini_max(models + "\ngemini-4-neon-xhigh"), "gemini-4-neon-xhigh"
        )
        with self.assertRaises(RuntimeError):
            selection.gemini_max(models, "gemini-4-neon-xhigh")

    def test_fighters(self):
        self.assertEqual(arena.arguments([]).characters, ["ZEN", "GARNET"])
        self.assertEqual(arena.arguments(["--characters", "lud", "nez"]).characters, ["LUD", "NEZ"])
        for name, cost in brains.SUPER_COST.items():
            state = {
                "you": {"character": name, "energy": cost},
                "opponent": {"character": "GARNET"},
            }
            self.assertIn(f"requiring {cost} energy", brains.prompt_for(state))
            self.assertEqual(brains.local_plan(state, 1)["charged"], "super")

    def test_preview(self):
        with patch("arena.subprocess.Popen") as proc, patch("arena.socket.socket") as sock:
            arena.run(arena.arguments(["local", "local", "--preview"]))
            arena.run(arena.arguments(["menu", "--preview"]))
            proc.assert_not_called()
            sock.assert_not_called()

    @patch("builtins.print")
    def test_busy_default(self, message):
        with patch("arena.socket.socket") as sock:
            probe = sock.return_value.__enter__.return_value
            probe.bind.side_effect = [OSError(errno.EADDRINUSE, "busy"), None]
            probe.getsockname.return_value = ("", 51000)
            self.assertEqual(arena.choose_port(31415, True), 51000)
            self.assertIn("51000", message.call_args.args[0])
            self.assertEqual([x.args[0][1] for x in probe.bind.call_args_list], [31415, 0])
        self.assertTrue(arena.arguments([]).auto_port)

    def test_explicit_busy_port(self):
        with patch("arena.socket.socket") as sock:
            probe = sock.return_value.__enter__.return_value
            probe.bind.side_effect = OSError(errno.EADDRINUSE, "busy")
            with self.assertRaisesRegex(RuntimeError, "Omit --port"):
                arena.choose_port(31416, False)
        self.assertFalse(arena.arguments(["--port", "31415"]).auto_port)

    def test_port_error(self):
        with patch("arena.socket.socket") as sock:
            sock.return_value.__enter__.return_value.bind.side_effect = OSError(
                errno.EACCES, "unavailable"
            )
            with self.assertRaises(PermissionError):
                arena.choose_port(31415, True)

    def test_move_allowlist(self):
        self.assertEqual(brains.parse_plan(RAW), tactics.demo(0))
        for bad in [
            "{}",
            "not JSON",
            RAW.replace("sweep", "unknown"),
            RAW.replace("punish", "unexpected"),
        ]:
            with self.assertRaises(ValueError):
                brains.parse_plan(bad)

    def test_mirrored_state(self):
        frame = FrameData(
            character_data=[
                CharacterData(hp=240, left=10, right=50),
                CharacterData(hp=380, left=350, right=390),
            ]
        )
        a, b = [observation(frame, p1, 3, []) for p1 in [True, False]]
        self.assertEqual(a["you"], b["opponent"])
        self.assertEqual(a["opponent"], b["you"])
        self.assertEqual(a["you"]["hp"], 240)
        self.assertEqual(b["you"]["hp"], 380)
        self.assertEqual(a["distance"], 340)
        self.assertEqual(a["distance"], b["distance"])

    def test_ko_default(self):
        o = arena.arguments(["local", "local"])
        self.assertEqual(o.turns, 30)
        cmd = arena.java_command(o)
        self.assertEqual(
            cmd[cmd.index("--limithp") + 1 : cmd.index("--limithp") + 3], ["400", "400"]
        )
        self.assertEqual(cmd[cmd.index("-f") + 1], "3600")
        self.assertEqual(brains.outcome([32, 0], 1200, 3600), (0, "KO"))
        self.assertEqual(brains.outcome([20, 22], 3600, 3600), (1, "TIME"))
        self.assertEqual(brains.outcome([0, 0], 3200, 3600), (None, "DOUBLE KO"))
        self.assertEqual(brains.outcome([20, 20], 3600, 3600), (None, "DRAW"))
        self.assertEqual(brains.outcome([-1, 1], 3600, 3600), (1, "KO"))
        with self.assertRaises(ValueError):
            brains.outcome([1, 1], 3200, 3600)

    def test_settings(self):
        args = arena.arguments(["codex", "gemini", "--turns", "3"])
        cmd = arena.java_command(args)
        self.assertIn("--input-sync", cmd)
        self.assertIn("--pyftg-mode", cmd)
        self.assertEqual(cmd[cmd.index("-f") + 1], "360")
        menu = arena.java_command(arena.arguments(["menu", "--turns", "3"]))
        self.assertNotIn("--input-sync", menu)
        self.assertNotIn("--pyftg-mode", menu)

    @patch.dict(os.environ, {"GEMINI_API_KEY": "fictional-test-key"})
    def test_codex_contract(self):
        def fake(cmd, **kwargs):
            self.assertEqual(cmd[:2], ["codex", "exec"])
            self.assertIn("read-only", cmd)
            self.assertNotIn("GEMINI_API_KEY", kwargs["env"])
            self.assertNotIn("fictional-test-key", kwargs["input"])
            self.assertEqual(
                json.loads(Path(cmd[cmd.index("--output-schema") + 1]).read_text()), brains.SCHEMA
            )
            Path(cmd[cmd.index("-o") + 1]).write_text(RAW)
            return subprocess.CompletedProcess(cmd, 0)

        with patch("brains.subprocess.run", side_effect=fake):
            self.assertEqual(brains.codex_plan("test", None, True)[0], brains.parse_plan(RAW))

    @patch.dict(
        os.environ,
        {
            "GEMINI_API_KEY": "fictional-test-key",
            "AGY_ADC_AUTH": "true",
            "GOOGLE_API_KEY": "fake",
            "GOOGLE_APPLICATION_CREDENTIALS": "fake",
        },
    )
    @patch("brains.subprocess.run")
    def test_google_sign_in_contract(self, run):
        reply = {
            "status": "SUCCESS",
            "structured_output": json.loads(RAW),
            "usage": {"total_tokens": 333},
            "conversation_id": "unused",
        }
        run.return_value = subprocess.CompletedProcess([], 0, json.dumps(reply), "")
        plan, usage = brains.gemini_plan("test", "gemini-4-hydrogen-low")
        self.assertEqual(plan, brains.parse_plan(RAW))
        self.assertEqual(usage, {"total_tokens": 333})
        self.assertEqual(run.call_count, 1)
        cmd = run.call_args.args[0]
        self.assertEqual(cmd[0], "agy")
        self.assertIn("--sandbox", cmd)
        self.assertNotIn("--dangerously-skip-permissions", cmd)
        self.assertIs(json.loads(cmd[cmd.index("--settings") + 1])["useG1Credits"], False)
        self.assertEqual(json.loads(cmd[cmd.index("--json-schema") + 1]), brains.SCHEMA)
        for key in [
            "GOOGLE_API_KEY",
            "GEMINI_API_KEY",
            "AGY_ADC_AUTH",
            "GOOGLE_APPLICATION_CREDENTIALS",
        ]:
            self.assertNotIn(key, run.call_args.kwargs["env"])

    @patch("brains._agy")
    def test_google_no_retry_when_quota_is_empty(self, agy):
        agy.return_value = subprocess.CompletedProcess(
            [], 1, '{"status":"ERROR","error":"quota"}', ""
        )
        with self.assertRaisesRegex(RuntimeError, "agy usage"):
            brains.gemini_plan("test", "gemini-helium-low")
        self.assertEqual(agy.call_count, 1)

    @patch("brains._agy")
    def test_google_serialized_response(self, agy):
        agy.return_value = subprocess.CompletedProcess(
            [], 0, json.dumps({"status": "SUCCESS", "response": RAW}), ""
        )
        self.assertEqual(brains.gemini_plan("test", "gemini-helium-low")[0], brains.parse_plan(RAW))
        agy.return_value = subprocess.CompletedProcess(
            [], 0, '{"status":"SUCCESS","response":"{}"}', ""
        )
        with self.assertRaises(ValueError):
            brains.gemini_plan("test", "gemini-helium-low")

    def test_google_model_selection(self):
        models = (
            "gemini-helium-high Gemini Helium (High)\ngemini-4-hydrogen-low Gemini Hydrogen (Low)"
        )
        self.assertEqual(brains._select_gemini(models), "gemini-4-hydrogen-low")
        self.assertEqual(brains._select_gemini("gemini-helium-low   example"), "gemini-helium-low")
        with self.assertRaises(RuntimeError):
            brains._select_gemini("other model")

    @patch("brains.shutil.which", return_value="/usr/local/bin/agy")
    @patch("brains._agy")
    def test_missing_login_blocks_match(self, agy, which):
        flags = "--settings --json-schema --print-timeout --no-server --sandbox --disable-slash-commands"
        agy.side_effect = [
            subprocess.CompletedProcess([], 0, flags, ""),
            subprocess.CompletedProcess([], 1, "", "signed out"),
        ]
        with self.assertRaisesRegex(RuntimeError, "agy login"):
            brains.check_gemini()
        self.assertEqual(agy.call_count, 2)

    def test_model_limit(self):
        options = arena.arguments(["codex", "local", "--turns", "1"])
        bot = arena.Fighter(1, "codex", options, MagicMock())
        bot.count = 1
        with patch("brains.codex_plan") as remote:
            with self.assertRaises(RuntimeError):
                bot.decide({})
            remote.assert_not_called()


class ContinuousInputs(unittest.TestCase):
    def setUp(self):
        from types import SimpleNamespace

        self.me = CharacterData(hp=400, left=100, right=140, control=True, front=True)
        self.enemy = CharacterData(hp=400, left=170, right=210, control=True)
        self.frame = FrameData(
            character_data=[self.me, self.enemy],
            current_frame_number=0,
            empty_flag=False,
            front=[True, False],
        )
        self.options = arena.arguments(["local", "local"])
        self.events = []
        self.bot = arena.Fighter(1, "local", self.options, self.events.append)
        self.bot.initialize(SimpleNamespace(character_names=["ZEN", "GARNET"]), True)
        self.bot.get_non_delay_frame_data(self.frame)
        self.bot.get_information(self.frame, True)
        self.plan = tactics.demo(0)
        self.bot.controller.install(self.plan)

    def test_strategy_validation(self):
        self.assertEqual(len(tactics.RULES), 14)
        self.assertEqual(set(tactics.COMMANDS), set().union(*map(set, tactics.CHOICES.values())))
        self.assertEqual(set(tactics.SCHEMA["required"]), set(self.plan))
        with self.assertRaises(ValueError):
            tactics.validate(dict(self.plan, in_air="jab"))
        with self.assertRaises(ValueError):
            tactics.validate(dict(self.plan, close="arbitrary command"))
        with self.assertRaises(ValueError):
            brains.parse_plan('{"close":"jab",' + json.dumps(self.plan)[1:])

    def test_full_minute_no_artificial_move_cap(self):
        # Synthetic always-ready player isolates controller logic from engine recovery.
        with (
            patch("brains.local_plan", return_value=self.plan) as strategy,
            patch("fighter.report"),
        ):
            for t in range(3600):
                self.frame.current_frame_number = t
                self.bot.processing()
            self.assertEqual(
                [x.args[0]["frame"] for x in strategy.call_args_list], [0, 900, 1800, 2700]
            )
            self.assertEqual(self.bot.input_count, 3600)
            self.assertEqual(self.bot.attack_count, 0)  # engine did not play any animation
            self.assertEqual(
                [x["move"] for x in self.events if x["event"] == "input"][:4],
                ["jab", "sweep", "jab", "sweep"],
            )
            self.frame.current_frame_number = 3600
            self.bot.processing()
            self.assertEqual(strategy.call_count, 4)
            self.assertEqual(self.bot.input_count, 3600)

    def test_recovery_and_immediate_reaction(self):
        with patch("brains.local_plan", return_value=self.plan), patch("fighter.report"):
            self.me.control = False
            self.bot.processing()
            self.assertEqual(self.bot.input_count, 0)
            self.frame.current_frame_number = 7
            self.me.control = True
            self.bot.processing()
            self.assertEqual(self.bot.input_count, 1)
            self.assertEqual(self.events[-1]["frame"], 7)
            self.frame.current_frame_number = 900
            self.enemy.hp = 0
            self.bot.processing()
            self.assertEqual((self.bot.count, self.bot.input_count), (1, 1))

    def test_real_state_drives_policy(self):
        from pyftg.models.attack_data import AttackData
        from pyftg.models.enums.action import Action
        from pyftg.models.enums.state import State
        from pyftg.models.hit_area import HitArea

        c = self.bot.controller
        self.assertEqual(c.situation(self.me, self.enemy, 250, []), "far")
        self.assertEqual(c.situation(self.me, self.enemy, 160, []), "mid")
        self.assertEqual(c.situation(self.me, self.enemy, 75, []), "close")
        self.enemy.action = Action.CROUCH_B
        self.enemy.remaining_frame = 17
        self.assertEqual(c.situation(self.me, self.enemy, 75, []), "vs_low")
        self.enemy.action = Action.STAND_GUARD
        self.assertEqual(c.situation(self.me, self.enemy, 75, []), "vs_guard")
        self.enemy.state = State.AIR
        self.assertEqual(c.situation(self.me, self.enemy, 75, []), "vs_jump")
        self.me.state = State.AIR
        self.assertEqual(c.situation(self.me, self.enemy, 75, []), "in_air")
        self.me.state = self.enemy.state = State.STAND
        self.enemy.action = Action.STAND
        self.me.energy = 150
        self.assertEqual(c.situation(self.me, self.enemy, 200, []), "charged")
        shot = AttackData(current_hit_area=HitArea(left=152, right=180), speed_x=-7)
        self.assertEqual(c.situation(self.me, self.enemy, 200, [shot]), "vs_projectile")
        shot.speed_x = 7
        self.assertEqual(c.situation(self.me, self.enemy, 200, [shot]), "charged")

    def test_reaction_interrupts_walk(self):
        from pyftg.models.enums.state import State

        c = self.bot.controller
        c.install(dict(self.plan, far="walk"))
        self.assertEqual(c.choose(0, self.me, self.enemy, 240, []), ("far", "walk", True))
        self.assertEqual(c.choose(1, self.me, self.enemy, 236, []), ("far", "walk", False))
        self.enemy.state = State.AIR
        self.assertEqual(c.choose(2, self.me, self.enemy, 170, []), ("vs_jump", "uppercut", True))

    def test_report_only_new_attack_starts(self):
        from pyftg.models.enums.action import Action

        self.me.control = False
        self.me.action = Action.STAND_A
        with patch("brains.local_plan", return_value=self.plan), patch("fighter.report"):
            for i, remaining in enumerate([18, 17, 16, 15, 18, 17]):
                self.frame.current_frame_number = i
                self.me.remaining_frame = remaining
                self.bot.processing()
        self.assertEqual(self.bot.attack_count, 2)
        self.assertEqual(self.bot.input_count, 0)

    def test_fighter_motion_tables(self):
        for name in brains.FIGHTERS:
            motions = tactics.motions(name)
            self.assertIn("STAND_D_DF_FC", motions)
            self.assertIn("CROUCH_B", motions)


if __name__ == "__main__":
    unittest.main()

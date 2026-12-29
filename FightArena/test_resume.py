"""Offline checks for the standalone resume helper. Never run a paid turn."""

import contextlib
import fcntl
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch, Mock

import cup
import entrants as E
import model_report


def read_helper():
    # Keep one portable .sh file for use with already installed v2.1 copies.
    wrapper = Path(__file__).with_name("FightArena-Resume.sh").read_text()
    source = wrapper.split("<<'PYTHON'\n", 1)[1].rsplit("\nPYTHON", 1)[0]
    mod = {"__name__": "resume_test"}
    exec(compile(source, "FightArena-Resume.sh", "exec"), mod)
    return mod


class ResumeTests(unittest.TestCase):
    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        self.stdout = stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.object(cup, "ROOT", self.root))
        stack.enter_context(patch.object(cup.arena, "GAME", self.root))
        stack.enter_context(patch.object(cup.broadcast, "ROOT", self.root))
        (self.root / ".build").mkdir()
        (self.root / ".build" / "Broadcast.class").touch()
        (self.root / "FightingICE.jar").touch()
        (self.root / "Watch-template.html").write_text("<html></html>")
        self.helper = read_helper()
        self.resolve = stack.enter_context(patch.object(E, "resolve", side_effect=self.local_model))
        stack.enter_context(patch.object(E, "test_turn", side_effect=AssertionError("repeated startup")))
        stack.enter_context(patch.object(E, "preflight", side_effect=AssertionError("full preflight")))
        stack.enter_context(patch.object(E, "decision", side_effect=AssertionError("real decision")))
        self.usage = stack.enter_context(patch.object(E.brains, "_agy", return_value=None))
        self.play = stack.enter_context(patch.object(cup, "play", side_effect=self.match))

    @staticmethod
    def local_model(name, cfg):
        return dict(id=cfg["model"], effort=cfg.get("effort"))

    @staticmethod
    def match(a, opts, game, plan, folder):
        return dict(providers=plan["providers"], characters=plan["characters"],
                    plans=[2, 2], elapsed_frames=500, log="matches/example/decisions.jsonl",
                    hp=[80, 0])

    def checkpoint(self, name="show", done=3, extra=()):
        folder = self.root / "cups" / name
        folder.mkdir(parents=True)
        args = cup.arguments(["live", "--name", name, "--max", "--interval", "5", *extra])
        cfg = cup.settings(args)
        models = {k: self.local_model(k, v) for k, v in cfg["selection"].items()}
        games = cup.new_games()
        for game in games[:done]:
            game["reverse_final"] = False
            plan = dict(cup.next_round(game, cfg), mode="live")
            cup.record(game, self.match(args, {}, game, plan, folder), plan)
            cup.advance(games)
        state = dict(games=games, options=cfg, models=models)
        (folder / "results.json").write_text(json.dumps(state))
        model_report.publish(folder / "preflight", models, "test",
                             [dict(player=k, turn=1, response_seconds=1) for k in models])
        return folder

    def invoke(self, *args):
        with patch.object(sys, "argv", ["FightArena-Resume.sh", *args]):
            self.helper["main"]()

    def test_status_is_read_only_even_before_first_launch(self):
        self.invoke()
        self.assertFalse((self.root / "cups").exists())
        folder = self.checkpoint()
        original = (folder / "results.json").read_bytes()
        self.invoke()
        self.assertEqual(original, (folder / "results.json").read_bytes())
        self.assertIn("3/4 matches saved", self.stdout.getvalue())
        self.resolve.assert_not_called()
        self.play.assert_not_called()

    def test_only_finalists_checked_and_final_restarted(self):
        folder = self.checkpoint()
        checkpoint = folder / "results.json"
        old = json.loads(checkpoint.read_text())
        old_cli = E.cli
        self.invoke("--resume", "show", "--no-window", "--intro", "0")
        self.assertIs(old_cli, E.cli)
        self.play.assert_called_once()
        opts, _, game, plan, _ = self.play.call_args.args
        self.assertEqual((opts.interval, opts.intro, opts.no_window), (5, 0, True))
        self.assertEqual(plan["stage"], "F")
        self.assertEqual({c.args[0] for c in self.resolve.call_args_list}, set(game["players"]))
        self.assertEqual(self.resolve.call_count, 2)
        new = json.loads(checkpoint.read_text())
        self.assertEqual(old["games"][:3], new["games"][:3])
        self.assertTrue(new["games"][3]["winner"])
        self.assertTrue((folder / "F.html").exists())
        with self.assertRaisesRegex(RuntimeError, "No matching"):
            self.invoke("--resume", "show")
        self.assertEqual(self.play.call_count, 1)

    def test_failed_attempt_does_not_change_results(self):
        folder = self.checkpoint()
        path = folder / "results.json"
        old = path.read_bytes()
        self.play.side_effect = RuntimeError("claude timed out")
        original = E.cli
        with self.assertRaisesRegex(RuntimeError, "timed out"):
            self.invoke("--resume", "--no-window")
        self.assertEqual(old, path.read_bytes())
        self.assertIs(E.cli, original)

    def test_fails_closed_for_multiple_cups_or_a_lock(self):
        folder = self.checkpoint()
        self.checkpoint("another")
        with self.assertRaisesRegex(RuntimeError, "Several unfinished"):
            self.invoke("--resume")
        with (folder / ".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaisesRegex(RuntimeError, "already running"):
                self.invoke("--resume", "show")
        self.resolve.assert_not_called()

    def test_rejects_bad_checkpoint_and_missing_preflight(self):
        folder = self.checkpoint()
        p = folder / "results.json"
        saved = json.loads(p.read_text())
        saved["games"][-1]["players"][0] = "claude"
        p.write_text(json.dumps(saved))
        with self.assertRaisesRegex(RuntimeError, "Inconsistent"):
            self.invoke("--resume", "show")
        folder2 = self.checkpoint("alt")
        (folder2 / "preflight" / "Models.csv").unlink()
        with self.assertRaisesRegex(RuntimeError, "Missing the initial"):
            self.invoke("--resume", "alt")
        self.resolve.assert_not_called()

    def test_rejects_different_selection_or_format(self):
        self.checkpoint("series", done=0, extra=["--series"])
        self.checkpoint("async1", done=0, extra=["--realtime"])
        for name in ("series", "async1"):
            with self.assertRaisesRegex(RuntimeError, "synchronized"):
                self.invoke("--resume", name)
        self.checkpoint()
        self.resolve.side_effect = lambda name, cfg: {"id": "changed"}
        with self.assertRaisesRegex(RuntimeError, "differs"):
            self.invoke("--resume", "show")
        self.play.assert_not_called()

    def test_zero_quota_stops_before_a_round(self):
        self.checkpoint()
        self.usage.return_value = subprocess.CompletedProcess(
            [], 0, stdout="Gemini Models   Weekly Limit Remaining   0%   2027-01-05"
        )
        with self.assertRaisesRegex(RuntimeError, "0% remaining"):
            self.invoke("--resume")
        self.play.assert_not_called()

    def test_only_claude_play_timeout_changes_and_no_retry(self):
        call = Mock(return_value="OK")
        self.helper["original_cli"] = call
        run = self.helper["longer_cli"]
        run(["claude", "auth", "status"], 25)
        call.assert_called_with(["claude", "auth", "status"], 25)
        run(["grok", "--help"], 20)
        call.assert_called_with(["grok", "--help"], 20)
        call.reset_mock()
        call.side_effect = RuntimeError("claude timed out")
        with self.assertRaisesRegex(RuntimeError, "600s"):
            run(["claude", "-p", "move"])
        call.assert_called_once_with(["claude", "-p", "move"], 600)


if __name__ == "__main__":
    unittest.main()

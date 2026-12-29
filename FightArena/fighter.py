"""FightingICE 7.1 pyftg adapter. One object per fighter, no shared tactics."""

from collections import Counter
from threading import Lock
from time import monotonic

from pyftg import AIInterface, CommandCenter, Key

import brains
import tactics
import timing
from brains import TURN_FRAMES

console = Lock()


def report(line):
    with console:
        print(line, flush=True)


def character(c):
    return {
        "hp": max(0, c.hp),
        "energy": c.energy,
        "x": (c.left + c.right) // 2,
        "state": c.state.name,
        "action": c.action.name,
        "recovery": c.remaining_frame,
        "can_act": c.control,
    }


def observation(frame, p1, turns_left, last_plan):
    player, enemy = frame.get_character(p1), frame.get_character(not p1)
    me, other = character(player), character(enemy)
    return {
        "frame": frame.current_frame_number,
        "turns_left_including_this": turns_left,
        "you": me,
        "opponent": other,
        "distance": abs(me["x"] - other["x"]),
        "incoming_projectiles": len(frame.get_projectiles_by_player(not p1)),
        "your_previous_plan": last_plan,
    }


class Fighter(AIInterface):
    def __init__(self, side, provider, options, log, ignore_config=False):
        self.side = side
        self.provider = provider
        self.options = options
        self.log = log
        self.ignore_config = ignore_config
        self.label = f"{provider.title()}P{side}"
        if hasattr(options, "cup"):
            import entrants

            label = entrants.NAMES[provider].replace(" ", "")
            if options.cup["mode"] == "demo":
                label = "Test" + str(list(entrants.NAMES).index(provider) + 1)
            self.label = options.cup.get("code", "") + f"{label}P{side}"
        self.interval = getattr(options, "cup", {}).get("refresh_frames", tactics.DEFAULT_INTERVAL)
        self.limit = options.turns * TURN_FRAMES
        self.max_decisions = (self.limit + self.interval - 1) // self.interval
        self.attack_count = 0
        self.input_count = 0
        self.last_motion = None
        self.last_enemy = None
        self.recent = Counter()
        self.previous_hp = (brains.START_HP, brains.START_HP)
        self.count = 0
        self.applied = 0
        self.model_turns = []
        self.last_score = (brains.START_HP, brains.START_HP)
        self.result = None
        self.frames = 0
        self.actions = set()

    def name(self):
        return self.label

    def is_blind(self):
        return False

    def initialize(self, game_data, player_number):
        self.p1 = player_number
        self.names = list(game_data.character_names)
        if self.names != list(self.options.characters):
            raise RuntimeError(f"Game loaded {self.names} instead of {self.options.characters}.")
        self.cost = brains.SUPER_COST[self.names[self.side - 1]]
        self.cc = CommandCenter()
        self.key = Key()
        self.frame = None
        self.plan = {}
        self.controller = tactics.Controller(
            self.names[self.side - 1], self.names[2 - self.side], self.cost
        )
        self.attacks = tactics.motions(self.names[self.side - 1])

    def get_non_delay_frame_data(self, frame_data):
        self.frame = frame_data

    def get_information(self, frame_data, is_control):
        self.control = is_control
        # --non-delay 2 supplies the current state via the separate callback above.
        if self.frame is None:
            self.frame = frame_data

    def get_screen_data(self, screen_data):
        pass

    def get_audio_data(self, audio_data):
        pass

    def begin(self, snapshot):
        if self.count >= self.max_decisions:
            raise RuntimeError("Decision limit reached. No further requests will be sent.")
        for key, index in (("you", self.side - 1), ("opponent", 2 - self.side)):
            name = self.names[index]
            snapshot[key].update(character=name, super_cost=brains.SUPER_COST[name])
        self.count += 1
        report(
            f"{self.label}  strategy {self.count}/{self.max_decisions}  "
            f"HP {snapshot['you']['hp']} vs {snapshot['opponent']['hp']}  choosing ..."
        )
        if hasattr(self.options, "cup"):
            attempt = self.options.cup.get("attempt", 1)
            if attempt > 1:
                snapshot["rematch"] = (
                    f"Attempt {attempt}. Previous round drawn. Vary your strategy to win."
                )
            if hasattr(self.options, "signal"):
                self.options.signal(self.count, self.max_decisions, self.provider)
            if hasattr(self.options, "pair"):
                snapshot["realtime"] = True
        if hasattr(self.options, "duel_signal") and self.provider != "local":
            self.options.duel_signal(self.count, self.max_decisions, self.side)
        self.log(dict(event="request", player=self.label, turn=self.count, frame=snapshot["frame"]))
        return lambda: self.request(snapshot)

    def request(self, snapshot):
        start = monotonic()
        usage = {}
        if hasattr(self.options, "cup"):
            import entrants

            token = timing.round_stop.set(self.options.stop)
            try:
                plan, usage = entrants.decide(
                    self.provider, snapshot, self.options.cup, self.options.stop
                )
            finally:
                timing.round_stop.reset(token)
        elif self.provider == "local":
            plan = brains.local_plan(snapshot, self.side)
        elif self.provider == "codex":
            plan, usage = brains.codex_plan(
                brains.prompt_for(snapshot),
                self.options.codex_model,
                self.ignore_config,
                self.options.effort,
            )
        else:
            plan, usage = brains.gemini_plan(brains.prompt_for(snapshot), self.options.gemini_model)
        return snapshot, plan, usage, round(monotonic() - start, 3)

    def decide(self, snapshot):
        ask = self.begin(snapshot)
        self.apply(ask(), snapshot["frame"])

    def apply(self, reply, frame):
        snapshot, plan, usage, seconds = reply
        if hasattr(self.options, "signal"):
            self.options.signal(self.count, self.max_decisions, self.provider, True)
        if hasattr(self.options, "duel_signal") and self.provider != "local":
            self.options.duel_signal(self.count, self.max_decisions, self.side, True)
        self.applied += 1
        if hasattr(self.options, "cup") and self.options.cup["mode"] == "live":
            self.model_turns.append(
                dict(
                    player=self.provider,
                    side=self.side,
                    turn=self.count,
                    reported_models=usage.get("reported_models", []),
                    response_seconds=seconds,
                    observed_at=round(snapshot["frame"] / 60, 3),
                    applied_at=round(frame / 60, 3),
                )
            )
        self.log(
            {
                "event": "plan",
                "player": self.label,
                "turn": self.count,
                "state": snapshot,
                "applied_frame": frame,
                "strategy": plan,
                "seconds": seconds,
                "usage": usage,
            }
        )
        report(f"{self.label}  {tactics.brief(plan)}  ({seconds:.2f}s)")
        self.controller.install(plan)
        self.plan = plan

    def processing(self):
        self.key = Key()
        f = self.frame
        if not f or f.empty_flag or f.current_frame_number < 0:
            return
        me, other = f.get_character(self.p1), f.get_character(not self.p1)
        if me is None or other is None:
            return
        self.frames += 1
        self.actions.add(me.action.name)
        frame = f.current_frame_number
        if self.p1 and hasattr(self.options, "cup"):
            # Only one observer logs the scoreboard. It is never a separate AI request.
            score = (max(0, me.hp), max(0, other.hp))
            if score != self.last_score:
                self.log({"event": "score", "frame": frame, "hp": score})
                self.last_score = score
                if hasattr(self.options, "update_board"):
                    self.options.update_board(score)
        if me.hp <= 0 or other.hp <= 0 or frame >= TURN_FRAMES * self.options.turns:
            return
        # Count actual observed attack animations, including whiffs. Never count
        # multi-button sequences or repeated guard inputs as a series of attacks.
        for own, actor, last, moves in (
            (True, me, self.last_motion, self.attacks),
            (False, other, self.last_enemy, self.controller.enemy_moves),
        ):
            action = actor.action.name
            motion = (action, actor.remaining_frame)
            if action in moves and (
                not last or last[0] != action or last[1] < actor.remaining_frame
            ):
                if own:
                    self.attack_count += 1
                    self.log(dict(event="attack", player=self.label, frame=frame, action=action))
                else:
                    self.recent[action] += 1
            if own:
                self.last_motion = motion
            else:
                self.last_enemy = motion

        def observe():
            snapshot = observation(f, self.p1, self.max_decisions - self.count, self.plan)
            snapshot["strategy_seconds"] = round(min(self.interval, self.limit - frame) / 60, 2)
            snapshot["seconds_left"] = round((self.limit - frame) / 60, 2)
            snapshot["opponent_recent_attacks"] = dict(self.recent.most_common(6))
            snapshot["last_period_hp_lost"] = {
                "you": self.previous_hp[0] - me.hp,
                "opponent": self.previous_hp[1] - other.hp,
            }
            self.recent.clear()
            self.previous_hp = (me.hp, other.hp)
            return snapshot

        if hasattr(self.options, "pair") and self.count:
            reply = self.options.pair.step(frame, self.side, lambda: self.begin(observe()))
            if reply is not None:
                self.apply(reply, frame)
        elif frame // self.interval >= self.count and self.count < self.max_decisions:
            self.decide(observe())
        self.cc.set_frame_data(f, self.p1)
        if not self.cc.get_skill_flag() and self.control and me.control:
            distance = abs((me.left + me.right - other.left - other.right) // 2)
            key, move, new = self.controller.choose(
                frame, me, other, distance, f.get_projectiles_by_player(not self.p1)
            )
            self.cc.command_call(tactics.COMMANDS[move])
            if new:
                self.input_count += 1
                if hasattr(self.options, "on_input"):
                    self.options.on_input(self.side, move)
                self.log(
                    dict(
                        event="input",
                        player=self.label,
                        frame=frame,
                        turn=self.applied,
                        condition=key,
                        move=move,
                    )
                )
        self.key = self.cc.get_skill_key()

    def input(self):
        return self.key

    def round_end(self, round_result):
        self.result = round_result

    def game_end(self):
        pass

    def close(self):
        pass

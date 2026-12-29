"""Map a player's validated situation choices to native FightingICE inputs."""

import csv
from collections import Counter
from functools import lru_cache
from pathlib import Path

# Every value is a pyftg CommandCenter action. No generated code is run.
COMMANDS = {
    "walk": "FORWARD_WALK",
    "dash": "DASH",
    "retreat": "BACK_STEP",
    "jump": "FOR_JUMP",
    "hop_back": "BACK_JUMP",
    "guard": "STAND_GUARD",
    "low_guard": "CROUCH_GUARD",
    "jab": "STAND_A",
    "kick": "STAND_B",
    "low_jab": "CROUCH_A",
    "sweep": "CROUCH_B",
    "lunge": "STAND_FA",
    "long_kick": "STAND_FB",
    "low_kick": "CROUCH_FB",
    "throw": "THROW_A",
    "heavy_throw": "THROW_B",
    "fireball": "STAND_D_DF_FB",
    "slow_shot": "STAND_D_DF_FA",
    "uppercut": "STAND_F_D_DFB",
    "slide": "STAND_D_DB_BB",
    "super": "STAND_D_DF_FC",
    "air_jab": "AIR_A",
    "air_kick": "AIR_B",
    "dive": "AIR_DB",
    "air_forward": "AIR_FB",
    "air_shot": "AIR_D_DF_FB",
    "air_guard": "AIR_GUARD",
}
LONG = "walk dash jump fireball slow_shot slide"
MID = "walk dash jump slide fireball long_kick low_kick lunge"
CLOSE = "jab kick low_jab sweep throw heavy_throw uppercut slide lunge"
RULES = {
    "far": LONG,
    "far_mix": LONG,
    "mid": MID,
    "mid_mix": MID,
    "close": CLOSE,
    "close_mix": CLOSE,
    "punish": CLOSE,
    "vs_guard": "throw heavy_throw sweep slide low_jab jab",
    "vs_jump": "uppercut guard retreat jab kick fireball",
    "vs_attack": "guard low_guard jab low_jab uppercut retreat",
    "vs_low": "low_guard retreat jump uppercut low_jab",
    "vs_projectile": "guard low_guard jump hop_back slide",
    "in_air": "air_jab air_kick dive air_forward air_shot air_guard",
    "charged": "super fireball slide uppercut",
}
CHOICES = {key: values.split() for key, values in RULES.items()}
SCHEMA = {
    "type": "object",
    "properties": {k: {"type": "string", "enum": v} for k, v in CHOICES.items()},
    "required": list(RULES),
    "additionalProperties": False,
}
DEFAULT_INTERVAL = 15 * 60


def validate(data):
    if not isinstance(data, dict) or set(data) != set(RULES):
        raise ValueError("A strategy needs all 14 situations and no extra fields.")
    for key, options in CHOICES.items():
        if not isinstance(data[key], str) or data[key] not in options:
            raise ValueError(f"Unsupported response for {key}.")
    return {k: data[k] for k in RULES}


def brief(plan):
    return "  /  ".join(
        f"{key} {plan[key]}" for key in ("far", "mid", "close", "vs_projectile", "charged")
    )


# Local practice profiles only. Live play never reads these profiles.
DEMO = (
    "dash fireball slide walk jab sweep uppercut throw uppercut jab low_guard jump air_kick super",
    "fireball slow_shot long_kick jump kick low_jab slide heavy_throw guard low_guard jump guard dive super",
    "jump dash lunge low_kick sweep kick uppercut sweep uppercut guard low_guard slide air_forward super",
    "slide jump long_kick dash uppercut jab heavy_throw throw retreat uppercut low_jab jump air_shot super",
    "slow_shot dash jump slide low_jab lunge kick slide uppercut retreat jump guard air_kick super",
)


def demo(index):
    return validate(dict(zip(RULES, DEMO[index % len(DEMO)].split(), strict=True)))


@lru_cache(maxsize=4)
def motions(character):
    # Static timing data shipped with the installed engine. Only observed animations
    # are used, never a peek at the opposing model's decisions.
    if character not in ("ZEN", "GARNET", "NEZ", "LUD"):
        raise ValueError("Unknown fighter.")
    path = (
        Path(__file__).parent / "FightingICE7.1" / "data" / "characters" / character / "Motion.csv"
    )
    with path.open(encoding="utf-8-sig", newline="") as src:
        return {
            r["motionName"]: (
                int(r["frameNumber"]),
                int(r["attack.StartUp"]) + int(r["attack.Active"]),
                int(r["attack.AttackType"]),
            )
            for r in csv.DictReader(src)
            if int(r["attack.AttackType"])
        }


def incoming(me, projectiles):
    for shot in projectiles:
        box = shot.current_hit_area
        if box.right < me.left:
            if shot.speed_x > 0 and me.left - box.right <= max(70, shot.speed_x * 12):
                return True
        elif box.left > me.right:
            if shot.speed_x < 0 and box.left - me.right <= max(70, -shot.speed_x * 12):
                return True
        else:
            return True
    return False


class Controller:
    """Reevaluate whenever a command may start. Movement and blocks hold real inputs."""

    def __init__(self, name, opponent, cost):
        self.cost = cost
        self.close = {"ZEN": 110, "GARNET": 92, "LUD": 120, "NEZ": 110}[name]
        self.enemy_moves = motions(opponent)
        self.counts = Counter()
        self.plan = {}
        self.last = None
        self.last_frame = -1

    def install(self, plan):
        self.plan = validate(plan)
        self.counts.clear()
        self.last = None

    def situation(self, me, enemy, distance, projectiles):
        if me.state.name == "AIR":
            return "in_air"
        if incoming(me, projectiles):
            return "vs_projectile"
        if enemy.state.name == "AIR" and distance < 195:
            return "vs_jump"
        motion = enemy.action.name
        move = self.enemy_moves.get(motion)
        if move and distance <= 170:
            total, end, kind = move
            elapsed = max(0, total - enemy.remaining_frame)
            if elapsed < end:
                return "vs_low" if kind == 3 else "vs_attack"
            if distance <= self.close and enemy.remaining_frame >= 5:
                return "punish"
        if distance <= self.close and "GUARD" in motion:
            return "vs_guard"
        if me.energy >= self.cost and enemy.state.name != "DOWN":
            if self.plan["charged"] == "super" or (
                not self.counts["charged"]
                and (distance <= self.close or self.plan["charged"] == "fireball")
            ):
                return "charged"
        if distance <= self.close and motion in ("STAND_RECOV", "CROUCH_RECOV"):
            return "punish"
        return "close" if distance <= self.close else "mid" if distance <= 220 else "far"

    def choose(self, frame, me, enemy, distance, projectiles):
        base = self.situation(me, enemy, distance, projectiles)
        # One walk or guard decision can require consecutive directional keys.
        # Let any new situation interrupt the hold immediately.
        if (
            self.last
            and self.last[0] == base
            and self.last[2] in ("dash", "walk", "guard", "low_guard", "air_guard")
            and frame - self.last_frame < 9
        ):
            return self.last[1], ("walk" if self.last[2] == "dash" else self.last[2]), False
        key = base
        if base in ("close", "mid", "far") and self.counts[base] % 2:
            key += "_mix"
        move = self.plan[key]
        self.counts[base] += 1
        self.last = (base, key, move)
        self.last_frame = frame
        return key, move, True

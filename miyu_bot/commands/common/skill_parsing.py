import re
from typing import List, Tuple

from miyu_bot.commands.common.argument_parsing import ArgumentError

SKILL_COUNT = 4


def parse_skills(skills: str, skill_duration_up: float = 0) -> List[Tuple[int, float]]:
    """Parses a skill list string into (score up, duration) pairs.

    Format:
        score_up := [0-9]+
        skill_time := 'x' float  // if not specified, default to 6.75 for 80% score up, and 9 otherwise
        skill := score_up skill_time?
        skills := skill (',' skill)*

    Examples: ``80,60`` or ``80x6.75,60x9,50x9,40x9``

    Durations are scaled by skill_duration_up (a percentage), and the result is
    padded to four skills by repeating the last one.
    The first skill is the leader skill.
    """
    skill_values: List[Tuple[int, float]] = []
    for skill in re.split(r"\s+|\s*,\s*", skills):
        skill = skill.strip()
        if not skill:
            raise ArgumentError("Invalid skill format")
        if skill[-1] == "x":
            score_up = int(skill[:-1])
            duration = 6.75 if score_up == 80 else 9
        elif "x" in skill:
            score_up, duration = skill.split("x")
            score_up = int(score_up)
            duration = float(duration)
        else:
            score_up = int(skill)
            duration = 6.75 if score_up == 80 else 9
        if not (0 <= score_up <= 200):
            raise ArgumentError("Invalid skill format")
        if not (0 <= duration <= 20):
            raise ArgumentError("Invalid skill format")
        skill_values.append((score_up, duration))

    # Apply skill duration up
    skill_values = [
        (score_up, duration * (1 + skill_duration_up / 100))
        for score_up, duration in skill_values
    ]

    if not skill_values or len(skill_values) > SKILL_COUNT:
        raise ArgumentError("Invalid skill format")

    if len(skill_values) < SKILL_COUNT:
        # Pad using last skill
        skill_values += [skill_values[-1]] * (SKILL_COUNT - len(skill_values))

    return skill_values

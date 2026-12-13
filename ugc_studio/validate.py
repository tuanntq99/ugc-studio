"""Gọi validate_shots.check của pipeline (scripts/), không chép luật sang app."""
import sys

from .paths import SCRIPTS


def check_shots(shots: dict) -> list[dict]:
    if str(SCRIPTS) not in sys.path:
        sys.path.insert(0, str(SCRIPTS))
    import validate_shots
    return validate_shots.check(shots)

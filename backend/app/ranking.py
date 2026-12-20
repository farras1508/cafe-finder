"""Match score: pure functions, no database or web code, so each part is easy to test.

score = 100 * (w_quality * quality + w_distance * distance + w_open * open + w_pref * pref)

Every part is a number from 0 to 1, and the weights are scaled to add up to 1,
so the score is always between 0 and 100.
"""
from dataclasses import dataclass
from math import asin, cos, radians, sin, sqrt

EARTH_RADIUS_M = 6_371_000

DEFAULT_WEIGHTS = {"quality": 0.20, "distance": 0.35, "open": 0.15, "pref": 0.30}

PRIOR_VOTES = 5      # "m": how many imaginary votes every cafe starts with
PRIOR_RATE = 0.5     # "C": those imaginary votes are half likes, half dislikes


def haversine_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Straight-line distance in metres between two lat/lng points."""
    dlat = radians(lat2 - lat1)
    dlng = radians(lng2 - lng1)
    a = sin(dlat / 2) ** 2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(dlng / 2) ** 2
    return 2 * EARTH_RADIUS_M * asin(sqrt(a))


@dataclass
class Signals:
    """What people have told us about one cafe."""
    likes: int = 0               # devices whose latest vote is thumbs up
    dislikes: int = 0            # devices whose latest vote is thumbs down
    my_vote: bool | None = None  # this device's latest vote (None = hasn't voted)
    saved: bool = False          # this device saved it as a favourite


def bayes_like_rate(likes: int, dislikes: int,
                    m: int = PRIOR_VOTES, c: float = PRIOR_RATE) -> float:
    """Bayesian average: 1 like out of 1 vote doesn't beat 40 likes out of 50.

    (likes + m * c) / (votes + m). With no votes it is exactly c (0.5).
    """
    return (likes + m * c) / (likes + dislikes + m)


def distance_score(distance_m: float | None, radius_m: int) -> float:
    """1.0 right next to you, 0.0 at the edge of the search circle."""
    if distance_m is None:
        return 0.0
    return max(0.0, min(1.0, 1 - distance_m / radius_m))


def open_score(open_now: bool | None) -> float:
    """Open = 1, closed = 0. Unknown hours (most OSM cafes) sit in the middle."""
    if open_now is None:
        return 0.5
    return 1.0 if open_now else 0.0


def pref_score(saved: bool, my_vote: bool | None) -> float:
    """Your own taste: a thumbs down wins over everything, then saved or liked."""
    if my_vote is False:
        return 0.0
    if saved or my_vote:
        return 1.0
    return 0.5


def normalise(weights: dict[str, float]) -> dict[str, float]:
    """Scale the weights so they add up to 1. All zeros means 'use the defaults'."""
    total = sum(weights.values())
    if total <= 0:
        return normalise(DEFAULT_WEIGHTS)
    return {k: v / total for k, v in weights.items()}


def _format_distance(m: float) -> str:
    return f"{round(m)} m away" if m < 1000 else f"{m / 1000:.1f} km away"


def match_score(distance_m: float | None, open_now: bool | None, radius_m: int,
                signals: Signals, weights: dict[str, float] | None = None
                ) -> tuple[float, dict[str, float], list[str]]:
    """Returns (score 0-100, points from each part, reasons to show the user)."""
    w = normalise(weights or DEFAULT_WEIGHTS)
    parts = {
        "quality": bayes_like_rate(signals.likes, signals.dislikes),
        "distance": distance_score(distance_m, radius_m),
        "open": open_score(open_now),
        "pref": pref_score(signals.saved, signals.my_vote),
    }
    points = {k: round(100 * w[k] * parts[k], 1) for k in parts}
    score = round(sum(points.values()), 1)

    reasons = []
    if distance_m is not None:
        reasons.append(_format_distance(distance_m))
    reasons.append({True: "Open now", False: "Closed now", None: "Hours unknown"}[open_now])
    if signals.saved:
        reasons.append("You saved this")
    if signals.my_vote is True:
        reasons.append("You liked this")
    elif signals.my_vote is False:
        reasons.append("You disliked this")
    votes = signals.likes + signals.dislikes
    if votes:
        reasons.append(f"{signals.likes} of {votes} people liked this")
    return score, points, reasons
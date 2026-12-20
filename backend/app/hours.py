import re
from datetime import datetime

DAYS = ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"]  # same order as datetime.weekday()
_TIME_RANGE = re.compile(r"^(\d{1,2}):(\d{2})-(\d{1,2}):(\d{2})$")
Week = dict[int, list[tuple[int, int]]]  # day -> [(start_minute, end_minute)]


def _parse_days(token: str) -> set[int]:
    days: set[int] = set()
    for piece in token.split(","):
        if "-" in piece:                      # a range like Mo-Fr or Fr-Mo
            a, b = piece.split("-", 1)
            i, j = DAYS.index(a), DAYS.index(b)  # ValueError if not a day
            while True:
                days.add(i)
                if i == j:
                    break
                i = (i + 1) % 7
        else:
            days.add(DAYS.index(piece))
    return days


def _parse_times(text: str) -> list[tuple[int, int]]:
    intervals = []
    for piece in text.split(","):
        m = _TIME_RANGE.match(piece.strip())
        if not m:
            raise ValueError(f"can't read times: {piece!r}")
        h1, m1, h2, m2 = map(int, m.groups())
        if h1 > 24 or h2 > 24 or m1 > 59 or m2 > 59:
            raise ValueError(f"bad time: {piece!r}")
        start, end = h1 * 60 + m1, h2 * 60 + m2
        if end <= start:          # e.g. 18:00-02:00 runs past midnight
            end += 24 * 60
        intervals.append((start, end))
    return intervals


def parse_week(spec: str) -> Week:
    week: Week = {d: [] for d in range(7)}
    for part in spec.split(";"):
        part = part.strip()
        if not part:
            continue
        head, _, rest = part.partition(" ")
        if head[:2] in DAYS:
            days, rest = _parse_days(head), rest.strip()
        else:                      # no days given = every day
            days, rest = set(range(7)), part
        if rest in ("off", "closed"):
            intervals = []
        elif rest == "24/7":
            intervals = [(0, 24 * 60)]
        else:
            intervals = _parse_times(rest)
        for d in days:             # later rules override earlier ones (OSM rule)
            week[d] = intervals
    return week


def is_open_now(spec: str | None, now: datetime) -> bool | None:
    """True/False if we can tell, None if hours are missing or too complex."""
    if not spec:
        return None
    try:
        week = parse_week(spec)
    except ValueError:
        return None
    today = now.weekday()
    minute = now.hour * 60 + now.minute
    if any(s <= minute < e for s, e in week[today]):
        return True
    yesterday = (today - 1) % 7    # yesterday's late shift running past midnight
    if any(s <= minute + 24 * 60 < e for s, e in week[yesterday]):
        return True
    return False
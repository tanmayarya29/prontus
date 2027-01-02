"""Which apps and websites Prontus opened, counted from the history already kept on this Mac.

Nothing new is stored, and a website is shown by its name alone, never the rest of its address.
"""

from __future__ import annotations

import re
import time
from collections import Counter
from urllib.parse import urlsplit

_SPAN = r"(?: today| this week| so far)?"
ASKED = re.compile(rf"(?:what|which)(?: all)?(?: apps?| sites?| websites?| apps? and (?:web)?sites?)? "
                   rf"(?:have you|did you) open(?:ed)?{_SPAN}|what have you opened{_SPAN}|"
                   r"(?:aaj )?(?:tumne |aapne )?kya(?: kya)? (?:khola|khola hai)", re.I)


def opened(rows: list[dict], since: float = 0.0) -> tuple[Counter, Counter]:
    """(apps, websites), each with how often."""
    apps, sites = Counter(), Counter()
    for row in rows:
        if row.get("at", 0) < since or not row.get("ok"):
            continue
        for step in row.get("steps") or []:
            if step.startswith("Open "):
                apps[step[5:]] += 1
            elif step.startswith("Go to ") and (host := urlsplit(step[6:]).hostname):
                sites[host.removeprefix("www.")] += 1
    return apps, sites


def midnight(days_back: int = 0) -> float:
    now = time.localtime()
    return time.mktime((now.tm_year, now.tm_mon, now.tm_mday - days_back, 0, 0, 0, 0, 0, -1))


def told(rows: list[dict], days: int = 1, most: int = 8) -> str:
    apps, sites = opened(rows, midnight(days - 1))
    span = "today" if days == 1 else f"in the last {days} days"
    if not apps and not sites:
        return f"I have not opened any app or website {span}."

    def listed(found: Counter) -> str:
        return ", ".join(f"{name} ({n})" for name, n in found.most_common(most)) or "none"

    return f"Opened {span}.\nApps: {listed(apps)}\nWebsites: {listed(sites)}"

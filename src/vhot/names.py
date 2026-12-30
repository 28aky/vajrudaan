"""How a BAQ is named in tables and reports: its formation (BAQ_53 -> 53 Inf Bde)."""

from __future__ import annotations

import re

_BAQ = re.compile(r"^baq[_\- ]?(\d+)$", re.IGNORECASE)


def formation(username: str | None) -> str:
    """BAQ_53 -> "53 Inf Bde", BAQ_268 -> "268 Inf Bde"; any other name in capitals."""
    if not username:
        return "-"
    m = _BAQ.match(username.strip())
    return f"{int(m.group(1))} Inf Bde" if m else username.upper()


# Since 1.9.1: the formations in the DIV_AQ's order, everywhere they are listed. Formations
# not named here come after, by number, then any other name.
FMN_ORDER = (109, 53, 268, 104)
_NUM = re.compile(r"(\d+)")


def fmn_key(name: str | None) -> tuple[int, int, str]:
    """Sort key for a BAQ username (BAQ_53) or a formation name (53 Inf Bde)."""
    s = (name or "").strip()
    m = _NUM.search(s)
    if not m:
        return (len(FMN_ORDER) + 1, 0, s.lower())
    n = int(m.group(1))
    return (FMN_ORDER.index(n), n, s.lower()) if n in FMN_ORDER else (len(FMN_ORDER), n, s.lower())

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

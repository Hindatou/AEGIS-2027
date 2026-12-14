"""Quarter helpers: 'YYYY-Qn' <-> integer index."""
from __future__ import annotations

import re

PATTERN = re.compile(r"^\d{4}-Q[1-4]$")


def q_index(period: str) -> int:
    year, q = period.split("-Q")
    return int(year) * 4 + int(q) - 1


def q_name(index: int) -> str:
    return f"{index // 4}-Q{index % 4 + 1}"


def q_range(first: str, last: str) -> list[str]:
    return [q_name(i) for i in range(q_index(first), q_index(last) + 1)]

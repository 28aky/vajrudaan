"""Collected validation findings: errors stop planning, warnings must be read."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from enum import Enum


class Severity(str, Enum):
    ERROR = "ERROR"
    WARNING = "WARNING"
    INFO = "INFO"


@dataclass(frozen=True)
class Issue:
    severity: Severity
    code: str
    message: str
    where: str = ""

    def __str__(self) -> str:
        loc = f" [{self.where}]" if self.where else ""
        return f"{self.severity.value:<7} {self.code}{loc}: {self.message}"


@dataclass
class Report:
    issues: list[Issue] = field(default_factory=list)

    def error(self, code: str, message: str, where: str = "") -> None:
        self.issues.append(Issue(Severity.ERROR, code, message, where))

    def warning(self, code: str, message: str, where: str = "") -> None:
        self.issues.append(Issue(Severity.WARNING, code, message, where))

    def info(self, code: str, message: str, where: str = "") -> None:
        self.issues.append(Issue(Severity.INFO, code, message, where))

    def extend(self, other: Report) -> None:
        self.issues.extend(other.issues)

    @property
    def errors(self) -> list[Issue]:
        return [i for i in self.issues if i.severity is Severity.ERROR]

    @property
    def warnings(self) -> list[Issue]:
        return [i for i in self.issues if i.severity is Severity.WARNING]

    @property
    def ok(self) -> bool:
        return not self.errors

    def codes(self) -> set[str]:
        return {i.code for i in self.issues}

    def format(self, max_per_code: int = 20) -> str:
        """Render issues, errors first, showing at most `max_per_code` of each code."""
        order = {Severity.ERROR: 0, Severity.WARNING: 1, Severity.INFO: 2}
        shown: Counter[str] = Counter()
        totals = Counter(i.code for i in self.issues)
        lines: list[str] = []
        for issue in sorted(self.issues, key=lambda i: order[i.severity]):
            shown[issue.code] += 1
            if shown[issue.code] <= max_per_code:
                lines.append(str(issue))
            elif shown[issue.code] == max_per_code + 1:
                lines.append(f"        ... {totals[issue.code] - max_per_code} more {issue.code}")
        lines.append(f"{len(self.errors)} error(s), {len(self.warnings)} warning(s)")
        return "\n".join(lines)

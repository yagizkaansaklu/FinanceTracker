"""Semantic Versioning (SemVer 2.0.0) parser and comparator."""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import total_ordering

from config.version import APP_VERSION

_SEMVER_RE = re.compile(
    r"^[vV]?"
    r"(?P<major>0|[1-9]\d*)\."
    r"(?P<minor>0|[1-9]\d*)\."
    r"(?P<patch>0|[1-9]\d*)"
    r"(?:-(?P<prerelease>[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?"
    r"(?:\+(?P<build>[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?$"
)


def _prerelease_key(prerelease: str) -> tuple[tuple[int, int | str], ...]:
    """SemVer 2.0.0 precedence for dot-separated pre-release identifiers."""
    parts: list[tuple[int, int | str]] = []
    for ident in prerelease.split("."):
        if ident.isdigit():
            # Numeric identifiers always have lower precedence than non-numeric
            parts.append((0, int(ident)))
        else:
            parts.append((1, ident.lower()))
    return tuple(parts)


@total_ordering
@dataclass(frozen=True)
class SemanticVersion:
    """Strictly parsed Semantic Version supporting 1.10.0 > 1.9.0 and pre-releases."""

    major: int
    minor: int
    patch: int
    prerelease: str | None = None

    @property
    def is_prerelease(self) -> bool:
        return bool(self.prerelease)

    def __str__(self) -> str:
        base = f"{self.major}.{self.minor}.{self.patch}"
        return f"{base}-{self.prerelease}" if self.prerelease else base

    def _compare_tuple(self) -> tuple[int, int, int, int, tuple[tuple[int, int | str], ...]]:
        # Stable release (flag=1) always sorts higher than pre-release (flag=0) of same X.Y.Z
        if self.prerelease is None:
            return (self.major, self.minor, self.patch, 1, ())
        return (self.major, self.minor, self.patch, 0, _prerelease_key(self.prerelease))

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, SemanticVersion):
            return NotImplemented
        return self._compare_tuple() == other._compare_tuple()

    def __lt__(self, other: object) -> bool:
        if not isinstance(other, SemanticVersion):
            return NotImplemented
        return self._compare_tuple() < other._compare_tuple()


def parse_version(raw: str) -> SemanticVersion:
    """Parse a SemVer string such as '1.0.0', 'v1.10.0', or '1.2.0-beta.1'."""
    if not isinstance(raw, str):
        raise ValueError("Sürüm metni geçersiz.")
    match = _SEMVER_RE.match(raw.strip())
    if not match:
        raise ValueError(f"Geçersiz SemVer sürümü: {raw!r}")
    return SemanticVersion(
        major=int(match.group("major")),
        minor=int(match.group("minor")),
        patch=int(match.group("patch")),
        prerelease=match.group("prerelease"),
    )


def get_current_version() -> SemanticVersion:
    """Return the centralized current application version."""
    return parse_version(APP_VERSION)


def is_newer_version(candidate: str | SemanticVersion, current: str | SemanticVersion | None = None) -> bool:
    """Return True if candidate version is strictly newer than current version."""
    cand_v = candidate if isinstance(candidate, SemanticVersion) else parse_version(candidate)
    curr_v = (
        get_current_version()
        if current is None
        else (current if isinstance(current, SemanticVersion) else parse_version(current))
    )
    return cand_v > curr_v

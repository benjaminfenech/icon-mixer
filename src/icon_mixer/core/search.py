"""Matching icon names the way people actually type them.

Icon naming is inconsistent about separators: Kora ships ``switchuser`` where
Breeze ships ``system-switch-user``. Plain substring matching never connects the
two, which makes exactly the icons you most need to find unreachable. Comparing
separator-stripped forms as well bridges that gap.
"""

from __future__ import annotations

_SEPARATORS = str.maketrans("", "", "-_. ")


def squash(text: str) -> str:
    """``system-switch-user`` -> ``systemswitchuser``."""
    return text.lower().translate(_SEPARATORS)


def tokenize(query: str) -> list[str]:
    """Split a query into the tokens that must all match."""
    return [token for token in query.lower().split() if token]


def matches(name: str, tokens: list[str]) -> bool:
    """Whether *name* satisfies every token, ignoring separator differences."""
    if not tokens:
        return True
    lowered = name.lower()
    squashed = squash(name)
    return all(
        token in lowered or squash(token) in squashed for token in tokens
    )

"""Activating a generated theme on the running desktop.

Nothing here runs on its own — the UI shows the exact command first and only
calls :func:`apply_theme` when the user clicks Apply.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass
from enum import Enum


class Desktop(str, Enum):
    KDE = "KDE"
    GNOME = "GNOME"
    XFCE = "XFCE"
    CINNAMON = "Cinnamon"
    MATE = "MATE"
    LXQT = "LXQt"
    UNKNOWN = "Unknown"


@dataclass(slots=True)
class ApplyPlan:
    """What activating the theme will do, so it can be shown before it happens."""

    desktop: Desktop
    commands: list[list[str]]
    manual_hint: str = ""

    @property
    def supported(self) -> bool:
        return bool(self.commands)

    def describe(self) -> str:
        if not self.commands:
            return self.manual_hint
        return "\n".join(" ".join(_quote(part) for part in cmd) for cmd in self.commands)


@dataclass(slots=True)
class ApplyResult:
    ok: bool
    message: str
    output: str = ""


def _quote(part: str) -> str:
    return f'"{part}"' if " " in part else part


def detect_desktop() -> Desktop:
    raw = (
        os.environ.get("XDG_CURRENT_DESKTOP")
        or os.environ.get("XDG_SESSION_DESKTOP")
        or os.environ.get("DESKTOP_SESSION")
        or ""
    ).lower()

    for token in raw.replace(";", ":").split(":"):
        token = token.strip()
        if token in ("kde", "plasma"):
            return Desktop.KDE
        if token in ("gnome", "gnome-classic", "ubuntu", "unity"):
            return Desktop.GNOME
        if token in ("xfce", "xubuntu"):
            return Desktop.XFCE
        if token in ("x-cinnamon", "cinnamon"):
            return Desktop.CINNAMON
        if token == "mate":
            return Desktop.MATE
        if token == "lxqt":
            return Desktop.LXQT
    return Desktop.UNKNOWN


def _gsettings(schema: str, theme_name: str) -> list[list[str]] | None:
    if shutil.which("gsettings") is None:
        return None
    return [["gsettings", "set", schema, "icon-theme", theme_name]]


def plan_apply(theme_name: str, desktop: Desktop | None = None) -> ApplyPlan:
    """Work out how this desktop switches icon themes, without running anything."""
    desktop = desktop or detect_desktop()

    if desktop is Desktop.KDE:
        if shutil.which("plasma-apply-icontheme"):
            return ApplyPlan(desktop, [["plasma-apply-icontheme", theme_name]])
        for tool in ("kwriteconfig6", "kwriteconfig5"):
            if shutil.which(tool):
                # Without plasma-apply-icontheme, running apps need a nudge.
                commands = [
                    [tool, "--file", "kdeglobals", "--group", "Icons", "--key", "Theme", theme_name]
                ]
                if shutil.which("qdbus"):
                    commands.append(
                        [
                            "qdbus",
                            "org.kde.KWin",
                            "/KWin",
                            "org.kde.KWin.reconfigure",
                        ]
                    )
                return ApplyPlan(desktop, commands)
        return ApplyPlan(
            desktop,
            [],
            manual_hint=(
                "Neither plasma-apply-icontheme nor kwriteconfig6 was found. "
                "Set the theme in System Settings → Appearance → Icons."
            ),
        )

    if desktop in (Desktop.GNOME, Desktop.CINNAMON, Desktop.MATE):
        schema = {
            Desktop.GNOME: "org.gnome.desktop.interface",
            Desktop.CINNAMON: "org.cinnamon.desktop.interface",
            Desktop.MATE: "org.mate.interface",
        }[desktop]
        commands = _gsettings(schema, theme_name)
        if commands:
            return ApplyPlan(desktop, commands)
        return ApplyPlan(
            desktop, [], manual_hint="gsettings was not found; set the theme in Settings."
        )

    if desktop is Desktop.XFCE:
        if shutil.which("xfconf-query"):
            return ApplyPlan(
                desktop,
                [
                    [
                        "xfconf-query",
                        "-c",
                        "xsettings",
                        "-p",
                        "/Net/IconThemeName",
                        "-s",
                        theme_name,
                    ]
                ],
            )
        return ApplyPlan(desktop, [], manual_hint="xfconf-query was not found.")

    return ApplyPlan(
        desktop,
        [],
        manual_hint=(
            f"Icon Mixer does not know how to switch icon themes on this desktop "
            f"({os.environ.get('XDG_CURRENT_DESKTOP', 'unknown')}). The theme is "
            f"installed as '{theme_name}' — select it in your appearance settings."
        ),
    )


def apply_theme(theme_name: str, desktop: Desktop | None = None) -> ApplyResult:
    """Run the plan for *theme_name*. Only ever called from an explicit Apply."""
    plan = plan_apply(theme_name, desktop)
    if not plan.supported:
        return ApplyResult(False, plan.manual_hint)

    transcript: list[str] = []
    for command in plan.commands:
        try:
            completed = subprocess.run(  # noqa: S603 - fixed argv, no shell
                command, capture_output=True, text=True, timeout=60, check=False
            )
        except (OSError, subprocess.SubprocessError) as exc:
            return ApplyResult(False, f"Could not run {command[0]}: {exc}", "\n".join(transcript))

        output = (completed.stdout or "") + (completed.stderr or "")
        transcript.append(f"$ {' '.join(command)}\n{output}".rstrip())
        if completed.returncode != 0:
            return ApplyResult(
                False,
                f"{command[0]} failed with exit code {completed.returncode}.",
                "\n".join(transcript),
            )

    return ApplyResult(
        True, f"'{theme_name}' is now the active icon theme.", "\n".join(transcript)
    )


def current_theme(desktop: Desktop | None = None) -> str | None:
    """Read the currently active icon theme, so it can be offered as the base."""
    desktop = desktop or detect_desktop()

    def run(command: list[str]) -> str | None:
        try:
            completed = subprocess.run(  # noqa: S603
                command, capture_output=True, text=True, timeout=15, check=False
            )
        except (OSError, subprocess.SubprocessError):
            return None
        if completed.returncode != 0:
            return None
        return completed.stdout.strip().strip("'\"") or None

    if desktop is Desktop.KDE:
        for tool in ("kreadconfig6", "kreadconfig5"):
            if shutil.which(tool):
                return run([tool, "--file", "kdeglobals", "--group", "Icons", "--key", "Theme"])
    elif desktop in (Desktop.GNOME, Desktop.CINNAMON, Desktop.MATE) and shutil.which("gsettings"):
        schema = {
            Desktop.GNOME: "org.gnome.desktop.interface",
            Desktop.CINNAMON: "org.cinnamon.desktop.interface",
            Desktop.MATE: "org.mate.interface",
        }[desktop]
        return run(["gsettings", "get", schema, "icon-theme"])
    elif desktop is Desktop.XFCE and shutil.which("xfconf-query"):
        return run(["xfconf-query", "-c", "xsettings", "-p", "/Net/IconThemeName"])
    return None

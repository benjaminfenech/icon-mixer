from __future__ import annotations

import subprocess

import pytest

from icon_mixer.core import apply
from icon_mixer.core.apply import Desktop


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("KDE", Desktop.KDE),
        ("plasma", Desktop.KDE),
        ("GNOME", Desktop.GNOME),
        ("ubuntu:GNOME", Desktop.GNOME),
        ("XFCE", Desktop.XFCE),
        ("X-Cinnamon", Desktop.CINNAMON),
        ("MATE", Desktop.MATE),
        ("LXQt", Desktop.LXQT),
        ("i3", Desktop.UNKNOWN),
        ("", Desktop.UNKNOWN),
    ],
)
def test_detect_desktop(monkeypatch: pytest.MonkeyPatch, value: str, expected: Desktop) -> None:
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", value)
    monkeypatch.delenv("XDG_SESSION_DESKTOP", raising=False)
    monkeypatch.delenv("DESKTOP_SESSION", raising=False)
    assert apply.detect_desktop() is expected


def _fake_which(available: set[str]):
    return lambda tool: f"/usr/bin/{tool}" if tool in available else None


def test_kde_plan_prefers_plasma_apply(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(apply.shutil, "which", _fake_which({"plasma-apply-icontheme"}))
    plan = apply.plan_apply("my-mix", Desktop.KDE)
    assert plan.supported
    assert plan.commands == [["plasma-apply-icontheme", "my-mix"]]
    assert plan.describe() == "plasma-apply-icontheme my-mix"


def test_kde_plan_falls_back_to_kwriteconfig(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(apply.shutil, "which", _fake_which({"kwriteconfig6"}))
    plan = apply.plan_apply("my-mix", Desktop.KDE)
    assert plan.commands[0][:2] == ["kwriteconfig6", "--file"]
    assert plan.commands[0][-1] == "my-mix"


def test_kde_plan_without_tools_gives_manual_hint(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(apply.shutil, "which", _fake_which(set()))
    plan = apply.plan_apply("my-mix", Desktop.KDE)
    assert not plan.supported
    assert "System Settings" in plan.manual_hint


def test_gnome_plan_uses_gsettings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(apply.shutil, "which", _fake_which({"gsettings"}))
    plan = apply.plan_apply("my-mix", Desktop.GNOME)
    assert plan.commands == [
        ["gsettings", "set", "org.gnome.desktop.interface", "icon-theme", "my-mix"]
    ]


def test_xfce_plan_uses_xfconf(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(apply.shutil, "which", _fake_which({"xfconf-query"}))
    plan = apply.plan_apply("my-mix", Desktop.XFCE)
    assert plan.commands[0][0] == "xfconf-query"
    assert plan.commands[0][-1] == "my-mix"


def test_unknown_desktop_explains_itself(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(apply.shutil, "which", _fake_which(set()))
    plan = apply.plan_apply("my-mix", Desktop.LXQT)
    assert not plan.supported
    assert "my-mix" in plan.manual_hint


def test_apply_runs_the_planned_commands(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(apply.shutil, "which", _fake_which({"plasma-apply-icontheme"}))
    seen: list[list[str]] = []

    def fake_run(command, **kwargs):
        seen.append(command)
        return subprocess.CompletedProcess(command, 0, stdout="ok\n", stderr="")

    monkeypatch.setattr(apply.subprocess, "run", fake_run)

    result = apply.apply_theme("my-mix", Desktop.KDE)
    assert result.ok
    assert seen == [["plasma-apply-icontheme", "my-mix"]]
    assert "my-mix" in result.message


def test_apply_reports_command_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(apply.shutil, "which", _fake_which({"plasma-apply-icontheme"}))

    def fake_run(command, **kwargs):
        return subprocess.CompletedProcess(command, 3, stdout="", stderr="no such theme\n")

    monkeypatch.setattr(apply.subprocess, "run", fake_run)

    result = apply.apply_theme("my-mix", Desktop.KDE)
    assert not result.ok
    assert "exit code 3" in result.message
    assert "no such theme" in result.output


def test_apply_does_nothing_when_unsupported(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(apply.shutil, "which", _fake_which(set()))

    def explode(*args, **kwargs):  # pragma: no cover - must never run
        raise AssertionError("no command should be executed")

    monkeypatch.setattr(apply.subprocess, "run", explode)

    result = apply.apply_theme("my-mix", Desktop.LXQT)
    assert not result.ok


def test_current_theme_reads_kde_config(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(apply.shutil, "which", _fake_which({"kreadconfig6"}))

    def fake_run(command, **kwargs):
        return subprocess.CompletedProcess(command, 0, stdout="breeze-dark\n", stderr="")

    monkeypatch.setattr(apply.subprocess, "run", fake_run)
    assert apply.current_theme(Desktop.KDE) == "breeze-dark"

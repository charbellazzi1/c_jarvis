"""Tests for the desktop tools."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from openjarvis.tools import desktop
from openjarvis.tools.desktop import LookAtScreenTool, OpenAppTool, WriteDocumentTool


@pytest.fixture
def opened(monkeypatch, tmp_path):
    commands: list[list[str]] = []
    monkeypatch.setattr(desktop, "_documents_dir", lambda: tmp_path / "Jarvis")
    monkeypatch.setattr(desktop.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(
        desktop.subprocess, "Popen", lambda cmd, **_: commands.append(cmd)
    )
    return commands


def test_document_is_saved_exactly_and_never_overwritten(opened, tmp_path):
    tool = WriteDocumentTool()
    first = tool.execute(title="../Genshin: codes", text="TsaritsasCallToArms\nB")
    second = tool.execute(title="../Genshin: codes", text="other")

    folder = tmp_path / "Jarvis"
    assert first.success and second.success
    assert (folder / "Genshin codes.txt").read_text() == "TsaritsasCallToArms\nB\n"
    assert (folder / "Genshin codes 2.txt").read_text() == "other\n"
    assert opened[0] == ["/usr/bin/mousepad", str(folder / "Genshin codes.txt")]


def test_empty_document_is_refused(opened, tmp_path):
    assert not WriteDocumentTool().execute(title="x", text=" ").success
    assert not opened and not (tmp_path / "Jarvis").exists()


def test_document_that_cannot_be_opened_is_not_reported_as_open(opened, monkeypatch):
    monkeypatch.setattr(desktop.shutil, "which", lambda name: None)
    result = WriteDocumentTool().execute(title="x", text="y")
    assert not result.success and "NOT opened" in result.content


APPS = {
    "org.xfce.mousepad.desktop": ("Mousepad", "mousepad"),
    "org.gnome.Nautilus.desktop": ("Files", "nautilus"),
    "code.desktop": ("Visual Studio Code", "code"),
    "firefox.desktop": ("Firefox", "firefox"),
}


@pytest.mark.parametrize(
    ("said", "expected"),
    [
        ("mouse pad", "org.xfce.mousepad.desktop"),
        ("Nautilus", "org.gnome.Nautilus.desktop"),
        ("visual studio", "code.desktop"),
        ("fire fax", "firefox.desktop"),
        ("photoshop", None),
        ("", None),
    ],
)
def test_finding_an_app_by_its_spoken_name(said, expected):
    assert desktop._find_app(said, APPS) == expected


def test_installed_apps_skip_hidden_and_overridden_ones(monkeypatch, tmp_path):
    def write(base, app_id, extra=""):
        folder = tmp_path / base / "applications"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / app_id).write_text(
            f"[Desktop Entry]\nName={base} {app_id}\nExec=/usr/bin/run %U\n{extra}"
        )

    write("own", "a.desktop")
    write("shared", "a.desktop")
    write("shared", "b.desktop", "NoDisplay=true\n")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "own"))
    monkeypatch.setenv("XDG_DATA_DIRS", str(tmp_path / "shared"))
    assert desktop._installed_apps() == {"a.desktop": ("own a.desktop", "run")}


def test_opening_an_unknown_app_runs_nothing(monkeypatch):
    monkeypatch.setattr(desktop, "_installed_apps", lambda: APPS)
    monkeypatch.setattr(desktop.subprocess, "run", lambda *a, **k: pytest.fail("ran"))
    assert not OpenAppTool().execute(name="photoshop").success


def _config(engine):
    return SimpleNamespace(engine=SimpleNamespace(default=engine))


def test_no_screenshot_is_taken_with_a_cloud_model(monkeypatch):
    monkeypatch.setattr(desktop, "load_config", lambda: _config("cloud"))
    monkeypatch.setattr(desktop, "_screenshots", lambda: pytest.fail("looked"))
    result = LookAtScreenTool().execute(question="what is this?")
    assert not result.success and "local model" in result.content


def test_refused_screenshot_is_an_error(monkeypatch):
    def refuse():
        raise RuntimeError("the desktop did not allow a screenshot")

    monkeypatch.setattr(desktop, "load_config", lambda: _config("ollama"))
    monkeypatch.setattr(desktop, "_screenshots", refuse)
    result = LookAtScreenTool().execute(question="what is this?")
    assert not result.success and "did not allow" in result.content

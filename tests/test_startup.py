import os
import shutil
import subprocess
import sys
import venv
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
AUTH_STUB = "AuthConfig = AuthMode = GraphAuthSession = GraphClient = None\n"


def test_pyinstaller_entry_help(tmp_path):
    # PyInstaller runs this script as __main__, outside the todo package.
    (tmp_path / "mtg_microsoft_auth.py").write_text(AUTH_STUB)
    paths = os.pathsep.join([str(ROOT / "src"), str(tmp_path)])
    result = subprocess.run(
        [sys.executable, ROOT / "src/todo/__main__.py", "--help"],
        cwd=tmp_path,
        env={**os.environ, "PYTHONPATH": paths},
        check=False,
        timeout=30,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert "Manage Microsoft To Do items" in result.stdout


@pytest.fixture
def invoke(tmp_path, monkeypatch):
    shell = shutil.which("pwsh") or shutil.which("powershell")
    if not shell:
        pytest.skip("PowerShell is required to run invoke.ps1")

    project = tmp_path / "Todo project"
    shutil.copytree(ROOT / "src/todo", project / "src/todo")
    script = shutil.copy(ROOT / "invoke.ps1", project)
    env = project / ".venv"
    venv.create(env, with_pip=False, symlinks=os.name != "nt")
    packages = next(env.rglob("site-packages"))
    # Reuse the test interpreter's dependencies behind an offline auth stand-in.
    (packages / "dependencies.pth").write_text("\n".join(sys.path))
    (packages / "mtg_microsoft_auth.py").write_text(
        AUTH_STUB + "print('packaged auth')\n"
    )
    monkeypatch.delenv("MTG_SHARED_AUTH_SRC", raising=False)
    monkeypatch.delenv("PYTHONPATH", raising=False)
    monkeypatch.setenv("PATH", str(env / ("Scripts" if os.name == "nt" else "bin")))

    def run(*args):
        return subprocess.run(
            [shell, "-NoProfile", "-NonInteractive", "-File", script, *args],
            cwd=tmp_path,
            check=False,
            timeout=30,
            capture_output=True,
            text=True,
        )

    return run


@pytest.mark.parametrize("sibling", [False, True])
def test_invoke_uses_packaged_auth_by_default(invoke, tmp_path, sibling):
    if sibling:
        source = tmp_path / "mtg-microsoft-auth/src"
        source.mkdir(parents=True)
        (source / "mtg_microsoft_auth.py").write_text(
            "raise AssertionError('implicit override')"
        )
    result = invoke("--help")
    assert result.returncode == 0, result.stderr
    assert "packaged auth" in result.stdout
    assert "Manage Microsoft To Do items" in result.stdout


def test_invoke_prefers_explicit_source(invoke, tmp_path, monkeypatch):
    source = tmp_path / "auth [dev]"
    source.mkdir()
    (source / "mtg_microsoft_auth.py").write_text(AUTH_STUB + "print('source auth')\n")
    monkeypatch.setenv("MTG_SHARED_AUTH_SRC", str(source))
    result = invoke("planner", "--help")
    assert result.returncode == 0, result.stderr
    assert "source auth" in result.stdout
    assert "Inspect Microsoft Planner" in result.stdout


@pytest.mark.parametrize("path", ["missing", "invoke.ps1"])
def test_invoke_rejects_invalid_override(invoke, tmp_path, monkeypatch, path):
    monkeypatch.setenv("MTG_SHARED_AUTH_SRC", str(tmp_path / "Todo project" / path))
    result = invoke("--help")
    assert result.returncode != 0
    assert "Shared auth source directory not found" in result.stderr
    assert "packaged auth" not in result.stdout

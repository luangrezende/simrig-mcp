import json
import re
from pathlib import Path

import pytest

import simrig_mcp
from simrig_mcp.__main__ import main

ROOT = Path(__file__).resolve().parents[1]
SERVER_FILES = sorted((ROOT / "registry").glob("*.server.json"))


def pyproject() -> dict:
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    project = text.split("[project]", 1)[1]
    return {"project": {key: re.search(rf'^{key} = "([^"]+)"', project, re.M).group(1) for key in ("name", "version")}}


def test_registry_files_exist_for_both_servers() -> None:
    assert [f.name for f in SERVER_FILES] == ["ac-config-mcp.server.json", "pimax-mcp.server.json", "shakeit-mcp.server.json"]


@pytest.mark.parametrize("path", SERVER_FILES, ids=lambda p: p.name)
def test_server_json_matches_package(path: Path) -> None:
    server = json.loads(path.read_text(encoding="utf-8"))
    version = pyproject()["project"]["version"]
    assert server["version"] == version == simrig_mcp.__version__
    package = server["packages"][0]
    assert package["identifier"] == pyproject()["project"]["name"]
    assert package["version"] == version
    assert len(server["description"]) <= 100 and len(server["title"]) <= 100
    assert package["packageArguments"][0]["value"] in {"acconfig", "pimax", "shakeit"}


@pytest.mark.parametrize("path", SERVER_FILES, ids=lambda p: p.name)
def test_readme_proves_ownership_for_registry(path: Path) -> None:
    name = json.loads(path.read_text(encoding="utf-8"))["name"]
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert re.search(rf"mcp-name: {re.escape(name)}(\s|-->|<)", readme)


def test_dispatcher_rejects_unknown_server(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == 2
    assert main(["simhub"]) == 2
    assert "usage" in capsys.readouterr().err


def test_dispatcher_runs_shakeit_audit_cli(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["shakeit-audit", str(tmp_path)]) == 1
    assert "no ShakeIt settings" in capsys.readouterr().out

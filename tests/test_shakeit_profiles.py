import json
from pathlib import Path

from simrig_mcp.shakeit import audit as A
from simrig_mcp.shakeit.server import ShakeItTools

MOTORS = {
    "LastGameProfiles": {"assettocorsa": "a", "automobilista2": "00000000-0000-0000-0000-000000000000"},
    "activeProfileId": "a",
    "OutputManager": {},
    "Profiles": [{"ProfileId": "a", "Name": "Coerente AC", "GameCode": "assettocorsa", "EffectsContainers": []},
                 {"ProfileId": "b", "Name": "Coerente AC B", "GameCode": "assettocorsa", "EffectsContainers": []}],
}


class Running:
    def __init__(self) -> None:
        self.simhub = False

    def __call__(self) -> bool:
        return self.simhub


def setup(tmp_path: Path) -> tuple[ShakeItTools, Path, Running]:
    common = tmp_path / "Common"
    common.mkdir()
    path = common / A.MOTORS_FILE
    path.write_bytes(json.dumps(MOTORS, indent=2).replace("\n", "\r\n").encode())
    running = Running()
    return ShakeItTools(common, data_dir=tmp_path / "data", simhub_running=running), path, running


def test_profiles_lists_names_and_active(tmp_path: Path) -> None:
    tools, _, _ = setup(tmp_path)
    result = tools.shakeit_profiles("motors")
    assert result["ok"] and result["active"] == "Coerente AC"
    assert [p["name"] for p in result["profiles"]] == ["Coerente AC", "Coerente AC B"]
    assert result["profiles"][0]["used_for_games"] == ["assettocorsa"]


def test_set_profile_needs_confirm_and_changes_only_the_two_values(tmp_path: Path) -> None:
    tools, path, _ = setup(tmp_path)
    before = path.read_bytes()
    dry = tools.shakeit_set_profile("motors", "Coerente AC B")
    assert not dry["ok"] and dry["dry_run"] and path.read_bytes() == before

    done = tools.shakeit_set_profile("motors", "Coerente AC B", confirm=True)
    assert done["ok"] and done["backup"]
    after = path.read_bytes()
    data = json.loads(after)
    assert data["activeProfileId"] == "b" and data["LastGameProfiles"]["assettocorsa"] == "b"
    assert data["LastGameProfiles"]["automobilista2"] == MOTORS["LastGameProfiles"]["automobilista2"]
    assert b"\r\n" in after and len(after) == len(before)


def test_set_profile_refuses_while_simhub_runs(tmp_path: Path) -> None:
    tools, path, running = setup(tmp_path)
    running.simhub = True
    result = tools.shakeit_set_profile("motors", "b", confirm=True)
    assert not result["ok"] and "close SimHub" in result["error"]
    assert json.loads(path.read_bytes())["activeProfileId"] == "a"


def test_set_profile_unknown_lists_available(tmp_path: Path) -> None:
    tools, _, _ = setup(tmp_path)
    result = tools.shakeit_set_profile("motors", "nope", confirm=True)
    assert not result["ok"] and result["available"] == ["Coerente AC", "Coerente AC B"]


def test_set_profile_adds_missing_game_entry(tmp_path: Path) -> None:
    tools, path, _ = setup(tmp_path)
    assert tools.shakeit_set_profile("motors", "b", game="iracing", confirm=True)["ok"]
    assert json.loads(path.read_bytes())["LastGameProfiles"]["iracing"] == "b"


def test_undo_restores_previous_file(tmp_path: Path) -> None:
    tools, path, _ = setup(tmp_path)
    original = path.read_bytes()
    tools.shakeit_set_profile("motors", "b", confirm=True)
    assert tools.shakeit_undo()["ok"]
    assert path.read_bytes() == original

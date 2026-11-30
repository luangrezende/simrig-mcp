import json
from pathlib import Path

from simrig_mcp.acconfig.paths import AcPaths
from simrig_mcp.acconfig.store import AcConfig


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_diff_without_backups(config: AcConfig) -> None:
    assert config.diff() == {"ok": False, "error": "no backups"}


def test_diff_lists_changed_keys_since_backup(config: AcConfig, paths: AcPaths) -> None:
    write(paths.documents_cfg / "video.ini", "[VIDEO]\nFULLSCREEN=1\nVSYNC=0\n\n[CAMERA]\nMODE=OPENVR\n")
    config.set("cfg/video.ini", "VIDEO", "FULLSCREEN", "0")
    config.set("cfg/video.ini", "CAMERA", "MODE", "DEFAULT")
    first = config.list_backups()[-1]["backup"]

    out = config.diff(first)

    assert out["ok"] and out["backup"] == first
    [entry] = out["files"]
    assert entry["status"] == "changed"
    assert {(c["section"], c["key"], c["backup"], c["current"]) for c in entry["keys"]} == {
        ("VIDEO", "FULLSCREEN", "1", "0"), ("CAMERA", "MODE", "OPENVR", "DEFAULT")}


def test_diff_defaults_to_latest_backup(config: AcConfig, paths: AcPaths) -> None:
    write(paths.documents_cfg / "video.ini", "[VIDEO]\nFULLSCREEN=1\n")
    config.set("cfg/video.ini", "VIDEO", "FULLSCREEN", "0")
    config.set("cfg/video.ini", "VIDEO", "VSYNC", "1")

    [entry] = config.diff()["files"]

    assert entry["keys"] == [{"section": "VIDEO", "key": "VSYNC", "backup": None, "current": "1"}]


def test_diff_reports_created_file(config: AcConfig, paths: AcPaths) -> None:
    config.set("ext/vr_tweaks.ini", "OPENXR_TWEAKS", "EYE_TRACKING", "1")

    [entry] = config.diff()["files"]

    assert entry["status"] == "created" and entry["file"].endswith("vr_tweaks.ini")


def test_diff_unknown_backup_lists_recent(config: AcConfig, paths: AcPaths) -> None:
    write(paths.documents_cfg / "video.ini", "[VIDEO]\nFULLSCREEN=1\n")
    config.set("cfg/video.ini", "VIDEO", "FULLSCREEN", "0")

    out = config.diff("nope")

    assert not out["ok"] and len(out["recent"]) == 1


def test_diff_falls_back_to_lines_for_comment_only_change(config: AcConfig, paths: AcPaths) -> None:
    target = paths.documents_cfg / "video.ini"
    write(target, "[VIDEO]\nFULLSCREEN=1\n")
    config.set("cfg/video.ini", "VIDEO", "FULLSCREEN", "0")
    write(target, "; tuned\n[VIDEO]\nFULLSCREEN=1\n")

    [entry] = config.diff()["files"]

    assert entry["status"] == "changed" and "+; tuned" in entry["diff"]


def test_diff_reads_video_preset_as_keys(config: AcConfig, paths: AcPaths) -> None:
    write(paths.documents_cfg / "video.ini", "[VIDEO]\nWIDTH=2560\n")
    preset = paths.video_presets / "VR.cmpreset"
    write(preset, json.dumps({"VideoData": "[VIDEO]\r\nWIDTH=1920\r\n"}))
    config.save_video_preset("VR")

    [entry] = config.diff()["files"]

    assert entry["keys"] == [{"section": "VIDEO", "key": "WIDTH", "backup": "1920", "current": "2560"}]


def car(paths: AcPaths, car_id: str, ui: str | None) -> None:
    d = paths.ac_root / "content" / "cars" / car_id
    d.mkdir(parents=True)
    if ui is not None:
        write(d / "ui" / "ui_car.json", ui)


def test_list_cars_with_setups_and_filter(config: AcConfig, paths: AcPaths) -> None:
    car(paths, "ks_ferrari_488_gt3", json.dumps({"name": "Ferrari 488 GT3", "brand": "Ferrari", "class": "race"}))
    car(paths, "ks_mazda_mx5_cup", json.dumps({"name": "Mazda MX-5 Cup", "brand": "Mazda", "version": "1.2"}))
    setups = paths.documents_cfg.parent / "setups" / "ks_ferrari_488_gt3"
    write(setups / "spa" / "quali.ini", "[X]\n")
    write(setups / "generic" / "last.ini", "[X]\n")

    out = config.list_content("cars", filter="ferrari")

    assert out["total"] == 1
    assert out["items"][0] == {"id": "ks_ferrari_488_gt3", "name": "Ferrari 488 GT3", "brand": "Ferrari",
                               "class": "race", "version": None, "setups": 1}


def test_list_cars_tolerates_loose_or_missing_ui_json(config: AcConfig, paths: AcPaths) -> None:
    car(paths, "mod_trailing", '{"name": "Trailing Comma",\n "brand": "Mod",}')
    car(paths, "mod_broken", '{"name": "Broken Car", "specs": {')
    car(paths, "mod_no_ui", None)

    items = {i["id"]: i for i in config.list_content("cars")["items"]}

    assert items["mod_trailing"]["brand"] == "Mod"
    assert items["mod_broken"]["name"] == "Broken Car"
    assert items["mod_no_ui"]["name"] is None


def test_list_tracks_with_layouts(config: AcConfig, paths: AcPaths) -> None:
    tracks = paths.ac_root / "content" / "tracks"
    write(tracks / "trento-bondone" / "ui" / "ui_track.json",
          json.dumps({"name": "Trento-Bondone", "length": "17619", "country": "Italy"}))
    write(tracks / "ks_nordschleife" / "ui" / "nordschleife" / "ui_track.json",
          json.dumps({"name": "Nordschleife", "length": "20832", "country": "Germany"}))
    write(tracks / "ks_nordschleife" / "ui" / "endurance" / "ui_track.json", json.dumps({"name": "Nordschleife 24h"}))

    out = config.list_content("tracks")
    by_id = {t["id"]: t for t in out["items"]}

    assert by_id["trento-bondone"]["layouts"] == [{"layout": "", "name": "Trento-Bondone", "length_m": "17619"}]
    assert [lay["layout"] for lay in by_id["ks_nordschleife"]["layouts"]] == ["endurance", "nordschleife"]
    assert config.list_content("tracks", filter="24h")["total"] == 1


def test_track_without_ui_takes_layouts_from_models_ini(config: AcConfig, paths: AcPaths) -> None:
    tracks = paths.ac_root / "content" / "tracks"
    write(tracks / "touge" / "models_downhill.ini", "")
    write(tracks / "touge" / "models_uphill.ini", "")
    write(tracks / "drift" / "models.ini", "")

    by_id = {t["id"]: t for t in config.list_content("tracks")["items"]}

    assert [lay["layout"] for lay in by_id["touge"]["layouts"]] == ["downhill", "uphill"]
    assert by_id["drift"]["layouts"] == [{"layout": "", "name": None, "length_m": None}]


def test_list_content_limit_and_bad_kind(config: AcConfig, paths: AcPaths) -> None:
    for i in range(3):
        car(paths, f"car{i}", json.dumps({"name": f"Car {i}"}))

    out = config.list_content("cars", limit=2)

    assert out["total"] == 3 and len(out["items"]) == 2 and out["truncated"]
    assert not config.list_content("skins")["ok"]

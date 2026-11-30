from pathlib import Path

from simrig_mcp.acconfig import store
from simrig_mcp.acconfig.paths import AcPaths
from simrig_mcp.acconfig.store import AcConfig

CSP_PAGE = '<a href="?get=0.2.11">v0.2.11 (recommended version)</a> <a href="?get=0.3.2">v0.3.2 (latest version)</a>'


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def install(paths: AcPaths) -> None:
    ext = paths.ac_root / "extension"
    write(ext / "config" / "data_manifest.ini", "[ℹ]\nFULLNAME=Information\n\n[VERSION]\n; hidden\nSHADERS_PATCH=0.3.1\n")
    write(ext / "weather" / "pure" / "manifest.ini", "[ABOUT]\nNAME = Pure Gamma\nVERSION = 3.59\n")
    write(ext / "weather" / "base" / "manifest.ini", "[ABOUT]\nNAME = Base\n")
    write(paths.ac_root / "apps" / "lua" / "Exilitay Realism" / "manifest.ini", "[ABOUT]\nNAME=Exilitay Realism\nVERSION=2.1\n")


def test_versions_reports_installed_csp_weather_and_lua_apps(config: AcConfig, paths: AcPaths) -> None:
    install(paths)
    v = config.versions()
    assert v["ok"] and v["csp"]["installed"] == "0.3.1"
    assert {"folder": "pure", "name": "Pure Gamma", "version": "3.59"} in v["weather"]
    assert {"app": "Exilitay Realism", "name": "Exilitay Realism", "version": "2.1"} in v["lua_apps"]
    assert "latest" not in v["csp"]


def test_versions_online_flags_newer_csp(config: AcConfig, paths: AcPaths, monkeypatch) -> None:
    install(paths)
    monkeypatch.setattr(store, "fetch_text", lambda url, timeout=15: CSP_PAGE)
    csp = config.versions(check_online=True)["csp"]
    assert csp["latest"] == "0.3.2" and csp["recommended"] == "0.2.11"
    assert csp["update_available"] is True


def test_versions_online_failure_is_reported_not_raised(config: AcConfig, paths: AcPaths, monkeypatch) -> None:
    install(paths)

    def boom(url, timeout=15):
        raise OSError("offline")

    monkeypatch.setattr(store, "fetch_text", boom)
    csp = config.versions(check_online=True)["csp"]
    assert csp["installed"] == "0.3.1" and "offline" in csp["online_error"]


def test_versions_without_csp(config: AcConfig) -> None:
    v = config.versions()
    assert v["ok"] and v["csp"]["installed"] is None

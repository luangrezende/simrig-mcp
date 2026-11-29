from pathlib import Path

import pytest

from simrig_mcp.acconfig.paths import AcPaths
from simrig_mcp.acconfig.store import AcConfig


class FakeProcesses:
    def __init__(self) -> None:
        self.ac_running = False
        self.cm_running = False

    def __call__(self) -> dict[str, bool]:
        return {"assetto_corsa_running": self.ac_running, "content_manager_running": self.cm_running}


@pytest.fixture
def processes() -> FakeProcesses:
    return FakeProcesses()


@pytest.fixture
def paths(tmp_path: Path) -> AcPaths:
    p = AcPaths(ac_root=tmp_path / "assettocorsa", documents_cfg=tmp_path / "docs" / "cfg",
                cm_presets=tmp_path / "cm" / "Presets", data_dir=tmp_path / "data")
    for d in (p.ac_root / "system" / "cfg" / "ppfilters", p.documents_cfg / "extension", p.csp_defaults,
              p.video_presets, p.csp_presets, p.ac_root / "apps" / "python" / "helicorsa", p.ac_root / "apps" / "lua"):
        d.mkdir(parents=True)
    return p


@pytest.fixture
def config(paths: AcPaths, processes: FakeProcesses) -> AcConfig:
    return AcConfig(paths, running=processes)

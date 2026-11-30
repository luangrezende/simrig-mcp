import asyncio

import pytest

from simrig_mcp.acconfig.server import build_server as build_acconfig
from simrig_mcp.acconfig.store import AcConfig
from simrig_mcp.pimax.server import PimaxTools
from simrig_mcp.pimax.server import build_server as build_pimax
from simrig_mcp.shakeit.server import ShakeItTools
from simrig_mcp.shakeit.server import build_server as build_shakeit


def tool_names(server) -> set[str]:
    return {t.name for t in asyncio.run(server.list_tools())}


def test_acconfig_tools_and_read_only_mode(config: AcConfig) -> None:
    full = tool_names(build_acconfig(config, read_only=False))
    read_only = tool_names(build_acconfig(config, read_only=True))
    assert {"ac_status", "ac_read", "ac_set", "ac_undo", "ac_install_mod", "ac_switch_mode", "ac_set_mode"} <= full
    assert {"ac_read", "ac_csp_doc", "ac_list_modes", "ac_crash_report"} <= read_only
    writes = {"ac_set", "ac_set_many", "ac_write_text", "ac_install_mod", "ac_undo", "ac_switch_mode", "ac_set_mode"}
    assert not writes & read_only


def hints(server) -> dict[str, dict]:
    out = {}
    for t in asyncio.run(server.list_tools()):
        a = t.annotations
        out[t.name] = a.model_dump(by_alias=True, exclude_none=True) if a else {}
    return out


def test_tools_say_whether_they_change_files(config: AcConfig, tmp_path) -> None:
    ac = hints(build_acconfig(config, read_only=False))
    assert ac["ac_read"]["readOnlyHint"] and ac["ac_diff"]["readOnlyHint"] and ac["ac_list_content"]["readOnlyHint"]
    assert ac["ac_set"] == {"readOnlyHint": False, "destructiveHint": True, "openWorldHint": False}
    assert ac["ac_versions"]["openWorldHint"]
    pimax = hints(build_pimax(PimaxTools(data_dir=tmp_path), read_only=False))
    assert pimax["pimax_status"]["readOnlyHint"] and pimax["pimax_set"]["destructiveHint"]
    assert pimax["pimax_save_session"] == {"readOnlyHint": False, "destructiveHint": False, "openWorldHint": False}


@pytest.mark.parametrize("server", ["acconfig", "pimax", "shakeit"])
def test_every_tool_documents_itself_and_its_parameters(server: str, config: AcConfig, tmp_path) -> None:
    built = {"acconfig": lambda: build_acconfig(config, read_only=False),
             "pimax": lambda: build_pimax(PimaxTools(data_dir=tmp_path), read_only=False),
             "shakeit": lambda: build_shakeit(ShakeItTools(common=tmp_path, data_dir=tmp_path), read_only=False)}[server]()
    tools = asyncio.run(built.list_tools())
    names = {t.name for t in tools}
    for tool in tools:
        schema = getattr(tool, "input_schema", None) or tool.inputSchema
        undocumented = [name for name, prop in schema.get("properties", {}).items() if not prop.get("description")]
        assert not undocumented, f"{tool.name}: {undocumented}"
        assert tool.annotations is not None, tool.name
        assert "\n " not in tool.description, f"{tool.name}: docstring indentation leaked"
        assert any(other in tool.description for other in names - {tool.name}), f"{tool.name} names no sibling tool"


def test_tool_schema_hides_self(config: AcConfig) -> None:
    tools = {t.name: t for t in asyncio.run(build_acconfig(config, read_only=False).list_tools())}
    tool = tools["ac_set"]
    schema = getattr(tool, "input_schema", None) or tool.inputSchema  # mcp 2.x renamed the field
    props = schema["properties"]
    assert set(props) == {"file", "section", "key", "value"}
    assert "Example" in tools["ac_set"].description


def test_pimax_read_only_mode(tmp_path) -> None:
    tools = PimaxTools(data_dir=tmp_path)
    assert "pimax_set" in tool_names(build_pimax(tools, read_only=False))
    assert tool_names(build_pimax(tools, read_only=True)) == {
        "pimax_status", "pimax_doctor", "pimax_settings", "pimax_runtime_state", "pimax_runtime_stats",
        "pimax_save_session", "pimax_compare"}

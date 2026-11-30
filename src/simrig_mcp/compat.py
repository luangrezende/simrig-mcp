import inspect
import re
from collections.abc import Callable

try:
    from mcp.server.mcpserver import MCPServer as FastMCP
except ImportError:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP  # type: ignore[no-redef,attr-defined]

__all__ = ["FastMCP", "add_tool", "env_flag"]


def env_flag(value: str | None) -> bool:
    return (value or "").strip().lower() in {"1", "true", "yes", "on"}


def add_tool(server: FastMCP, fn: Callable, name: str, *, read_only: bool, destructive: bool = False,
             open_world: bool = False) -> None:
    """Register fn with MCP tool hints, so clients can tell a read from a change. Older mcp: plain registration."""
    description = re.sub(r"(?<!\n)\n(?!\n)", " ", inspect.getdoc(fn) or "")
    try:
        from mcp.types import ToolAnnotations
    except ImportError:
        server.tool(name=name, description=description)(fn)
        return
    if "annotations" not in inspect.signature(server.tool).parameters:
        server.tool(name=name, description=description)(fn)
        return
    hints = ToolAnnotations.model_validate({"readOnlyHint": read_only, "destructiveHint": destructive and not read_only,
                                            "openWorldHint": open_world})
    server.tool(name=name, description=description, annotations=hints)(fn)

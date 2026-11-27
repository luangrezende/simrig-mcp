"""MCP server "shakeit": read-only audit of SimHub ShakeIt settings (bass shakers, motors, belt)."""
from __future__ import annotations

from pathlib import Path

from ..compat import FastMCP
from . import audit as A


class ShakeItTools:
    def __init__(self, common: Path | None = None):
        self.common = common

    def _settings(self) -> tuple[Path, dict]:
        common = self.common or A.default_common_dir()
        return common, A.load_settings(common)

    def shakeit_audit(self) -> dict:
        """Audit the active ShakeIt profiles: events rendered by several devices (bass shakers, motors, belt),
        stacked continuous effects, redundant effect pairs, gain headroom, filters and unrouted motor effects.
        Read-only; reads SimHub's settings files, so SimHub does not need to be running."""
        return A.audit_dir(self.common)

    def shakeit_effects(self, device: str = "bass") -> dict:
        """Effects of the active profile for device 'bass' or 'motors': enabled, gain, filter, output type,
        and for motors whether the effect is routed to an enabled channel."""
        if device not in {"bass", "motors"}:
            return {"ok": False, "error": "device must be 'bass' or 'motors'"}
        result = A.audit_dir(self.common)
        if not result.get("ok"):
            return result
        return {"ok": True, "profile": result[device]["profile"], "effects": result[device]["effects"]}

    def shakeit_outputs(self) -> dict:
        """Bass shaker sound outputs (filters, latency mode, channels) and the motor routing table
        (effect and wheel position -> motor channels with gain) for every motor output (Arduino, Fanatec, ...)."""
        common, s = self._settings()
        return {"ok": True, "source": str(common), "bass_outputs": A.bass_outputs(s["bass"], A.active_profile(s["bass"])),
                "motor_routing": A.motor_routing(s["motors"], A.active_profile(s["motors"]))}


def build_server(tools: ShakeItTools | None = None) -> FastMCP:
    tools = tools or ShakeItTools()
    mcp = FastMCP("shakeit")
    for fn in (tools.shakeit_audit, tools.shakeit_effects, tools.shakeit_outputs):
        mcp.tool(name=fn.__name__)(fn)
    return mcp


def main() -> None:
    build_server().run()


if __name__ == "__main__":
    main()

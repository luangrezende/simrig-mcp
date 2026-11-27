import sys

SERVERS = {"acconfig", "pimax", "shakeit"}
USAGE = "usage: simrig-mcp {acconfig|pimax|shakeit}  |  simrig-mcp shakeit-audit [SimHub PluginsData\\Common] [--json]"


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args and args[0] == "shakeit-audit":
        from .shakeit.audit import main as audit_cli

        return audit_cli(args[1:])
    if not args or args[0] not in SERVERS:
        print(USAGE, file=sys.stderr)
        return 2
    if args[0] == "acconfig":
        from .acconfig.server import main as run
    elif args[0] == "pimax":
        from .pimax.server import main as run
    else:
        from .shakeit.server import main as run
    sys.argv = [f"simrig-mcp {args[0]}", *args[1:]]
    run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

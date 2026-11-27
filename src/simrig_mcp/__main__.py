import sys

USAGE = "usage: simrig-mcp {acconfig|pimax}"


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if not args or args[0] not in {"acconfig", "pimax"}:
        print(USAGE, file=sys.stderr)
        return 2
    if args[0] == "acconfig":
        from .acconfig.server import main as run
    else:
        from .pimax.server import main as run
    sys.argv = [f"simrig-mcp {args[0]}", *args[1:]]
    run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

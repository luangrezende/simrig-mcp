"""Line-preserving INI editing: comments, BOM and line endings survive a round trip."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

BOM = b"\xef\xbb\xbf"


@dataclass(frozen=True)
class TextFormat:
    bom: bool = False
    newline: str = "\r\n"


def load(path: Path) -> tuple[list[str], TextFormat]:
    raw = path.read_bytes() if path.exists() else b""
    bom = raw.startswith(BOM)
    text = raw[len(BOM):] if bom else raw
    decoded = text.decode("utf-8", errors="surrogateescape")
    if not decoded:
        return [], TextFormat(bom=bom)
    newline = "\r\n" if "\r\n" in decoded else "\n"
    return decoded.splitlines(), TextFormat(bom=bom, newline=newline)


def save(path: Path, lines: list[str], fmt: TextFormat) -> None:
    data = (fmt.newline.join(lines) + fmt.newline).encode("utf-8", errors="surrogateescape")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((BOM if fmt.bom else b"") + data)


def _strip_inline_comment(value: str) -> str:
    return value.split(" ;")[0].strip()


def parse(lines: list[str]) -> dict[str, dict[str, str]]:
    data: dict[str, dict[str, str]] = {}
    section = ""
    for line in lines:
        s = line.strip()
        if not s or s.startswith((";", "#")):
            continue
        if s.startswith("[") and s.endswith("]"):
            section = s[1:-1]
            data.setdefault(section, {})
        elif "=" in s:
            key, _, value = s.partition("=")
            data.setdefault(section, {})[key.strip()] = _strip_inline_comment(value)
    return data


def parse_sections(lines: list[str]) -> list[tuple[str, list[str]]]:
    sections: list[tuple[str, list[str]]] = []
    current: tuple[str, list[str]] | None = None
    for line in lines:
        s = line.strip()
        if not s or s.startswith(";"):
            continue
        if s.startswith("[") and s.endswith("]"):
            current = (s[1:-1], [])
            sections.append(current)
        elif current is not None and "=" in s:
            current[1].append(s)
    return sections


def _is_section(line: str) -> bool:
    s = line.strip()
    return s.startswith("[") and s.endswith("]")


def set_key(lines: list[str], section: str, key: str, value: str) -> tuple[list[str], str | None]:
    """Replace or insert key=value inside section. Returns (new_lines, previous_value)."""
    out = list(lines)
    if section == "":
        start = -1
    else:
        start = next((i for i, line in enumerate(out) if line.strip() == f"[{section}]"), None)
        if start is None:
            while out and not out[-1].strip():
                out.pop()
            out += ["", f"[{section}]", f"{key}={value}"] if out else [f"[{section}]", f"{key}={value}"]
            return out, None
    end = next((j for j in range(start + 1, len(out)) if _is_section(out[j])), len(out))
    for j in range(start + 1, end):
        s = out[j].strip()
        if not s or s.startswith((";", "#")):
            continue
        k, sep, v = s.partition("=")
        if sep and k.strip() == key:
            indent = out[j][: len(out[j]) - len(out[j].lstrip())]
            out[j] = f"{indent}{key}={value}"
            return out, _strip_inline_comment(v)
    insert_at = end
    while insert_at > start + 1 and not out[insert_at - 1].strip():
        insert_at -= 1
    out.insert(insert_at, f"{key}={value}")
    return out, None

"""Line-preserving INI editing: comments, BOM and line endings survive a round trip."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

BOM = b"\xef\xbb\xbf"
_INLINE_COMMENT = re.compile(r"\s;")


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
    return _INLINE_COMMENT.split(value, maxsplit=1)[0].strip()


def section_name(line: str) -> str | None:
    """'[CAMERA]' and '[CAMERA] ; main cam' are both the header of CAMERA; anything else is not a header."""
    s = line.strip()
    if not s.startswith("["):
        return None
    close = s.find("]")
    rest = s[close + 1:].strip() if close > 0 else None
    if rest is None or (rest and not rest.startswith((";", "#"))):
        return None
    return s[1:close]


def parse(lines: list[str]) -> dict[str, dict[str, str]]:
    data: dict[str, dict[str, str]] = {}
    section = ""
    for line in lines:
        s = line.strip()
        if not s or s.startswith((";", "#")):
            continue
        name = section_name(s)
        if name is not None:
            section = name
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
        name = section_name(s)
        if name is not None:
            current = (name, [])
            sections.append(current)
        elif current is not None and "=" in s:
            current[1].append(s)
    return sections


def _is_section(line: str) -> bool:
    return section_name(line) is not None


def _replace_value(line: str, value: str) -> str:
    """Swap only the value: indent, spacing around '=' and a trailing comment after whitespace are kept."""
    left, _, right = line.partition("=")
    lead = right[: len(right) - len(right.lstrip())]
    comment = _INLINE_COMMENT.search(right)
    tail = right[comment.start():] if comment else ""
    return f"{left}={lead}{value}{tail}"


def set_key(lines: list[str], section: str, key: str, value: str) -> tuple[list[str], str | None]:
    """Replace or insert key=value inside section. Returns (new_lines, previous_value)."""
    out = list(lines)
    found = -1 if section == "" else next((i for i, line in enumerate(out) if section_name(line) == section), None)
    if found is None:
        while out and not out[-1].strip():
            out.pop()
        out += ["", f"[{section}]", f"{key}={value}"] if out else [f"[{section}]", f"{key}={value}"]
        return out, None
    start = found
    end = next((j for j in range(start + 1, len(out)) if _is_section(out[j])), len(out))
    for j in range(start + 1, end):
        s = out[j].strip()
        if not s or s.startswith((";", "#")):
            continue
        k, sep, v = s.partition("=")
        if sep and k.strip() == key:
            out[j] = _replace_value(out[j], value)
            return out, _strip_inline_comment(v)
    insert_at = end
    while insert_at > start + 1 and not out[insert_at - 1].strip():
        insert_at -= 1
    out.insert(insert_at, f"{key}={value}")
    return out, None

from pathlib import Path

from simrig_mcp.acconfig import ini


def test_round_trip_keeps_bom_crlf_and_comments(tmp_path: Path) -> None:
    path = tmp_path / "video.ini"
    original = b"\xef\xbb\xbf; header\r\n[CAMERA]\r\nMODE=OPENVR ; comment\r\n\r\n[MIRROR]\r\nSIZE=512\r\n"
    path.write_bytes(original)
    lines, fmt = ini.load(path)
    ini.save(path, lines, fmt)
    assert path.read_bytes() == original


def test_parse_strips_inline_comments() -> None:
    data = ini.parse(["[CAMERA]", "MODE=OPENVR ; comment", "# note", "[MIRROR]", "SIZE=512"])
    assert data == {"CAMERA": {"MODE": "OPENVR"}, "MIRROR": {"SIZE": "512"}}


def test_set_key_replaces_in_place_preserving_indent() -> None:
    lines = ["[A]", "  X=1 ; doc", "[B]", "X=2"]
    out, old = ini.set_key(lines, "A", "X", "5")
    assert old == "1"
    assert out == ["[A]", "  X=5", "[B]", "X=2"]


def test_set_key_inserts_before_trailing_blank_lines_of_section() -> None:
    out, old = ini.set_key(["[A]", "X=1", "", "[B]", "Y=2"], "A", "Z", "3")
    assert old is None
    assert out == ["[A]", "X=1", "Z=3", "", "[B]", "Y=2"]


def test_set_key_creates_missing_section() -> None:
    out, _ = ini.set_key(["[A]", "X=1", ""], "OPENXR_TWEAKS", "EYE_TRACKING", "1")
    assert out == ["[A]", "X=1", "", "[OPENXR_TWEAKS]", "EYE_TRACKING=1"]
    assert ini.set_key([], "S", "K", "V")[0] == ["[S]", "K=V"]


def test_set_key_ignores_commented_key() -> None:
    out, old = ini.set_key(["[A]", ";X=1", "X=2"], "A", "X", "3")
    assert old == "2"
    assert out == ["[A]", ";X=1", "X=3"]


def test_missing_file_defaults_to_crlf(tmp_path: Path) -> None:
    lines, fmt = ini.load(tmp_path / "nope.ini")
    assert lines == []
    assert fmt.newline == "\r\n" and not fmt.bom

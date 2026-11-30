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
    assert out == ["[A]", "  X=5 ; doc", "[B]", "X=2"]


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


COMMENTED_HEADER = ["[VIDEO]", "WIDTH=2560", "", "[CAMERA] ; main cam", "MODE=1", "", "[ASSETTOCORSA]", "X=1"]


def test_header_with_inline_comment_is_a_section_for_set_key() -> None:
    out, previous = ini.set_key(COMMENTED_HEADER, "VIDEO", "MODE", "3")
    assert previous is None
    assert ini.parse(out)["CAMERA"]["MODE"] == "1"
    assert ini.parse(out)["VIDEO"]["MODE"] == "3"


def test_existing_section_with_commented_header_is_reused() -> None:
    out, previous = ini.set_key(COMMENTED_HEADER, "CAMERA", "MODE", "3")
    assert previous == "1"
    assert sum(1 for line in out if line.strip().startswith("[CAMERA]")) == 1
    assert "[CAMERA] ; main cam" in out


def test_parse_reads_commented_headers() -> None:
    data = ini.parse(COMMENTED_HEADER)
    assert data["CAMERA"] == {"MODE": "1"} and "MODE" not in data["VIDEO"]
    assert [name for name, _ in ini.parse_sections(COMMENTED_HEADER)] == ["VIDEO", "CAMERA", "ASSETTOCORSA"]


def test_set_key_keeps_spacing_and_inline_comment() -> None:
    out, previous = ini.set_key(["[VIDEO]", "FULLSCREEN = 1 ; note"], "VIDEO", "FULLSCREEN", "0")
    assert previous == "1"
    assert out[1] == "FULLSCREEN = 0 ; note"


def test_parse_strips_comment_after_tab() -> None:
    assert ini.parse(["[VIDEO]", "FPS=60\t; note"])["VIDEO"]["FPS"] == "60"


def test_set_key_keeps_comment_after_tab() -> None:
    out, previous = ini.set_key(["[VIDEO]", "FPS=60\t; note"], "VIDEO", "FPS", "90")
    assert previous == "60"
    assert out[1] == "FPS=90\t; note"


def test_semicolon_inside_value_is_not_a_comment() -> None:
    assert ini.parse(["[A]", "PATH=a;b"])["A"]["PATH"] == "a;b"


def test_bracket_text_that_is_not_a_header_stays_a_value() -> None:
    assert ini.parse(["[A]", "LIST=[1,2] extra"])["A"]["LIST"] == "[1,2] extra"

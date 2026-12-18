import io

from agentos_ingestion.connectors.jsonl import JsonlLines


def _read(data: bytes, offset: int = 0, max_record: int = 100, chunk: int = 4) -> JsonlLines:
    return JsonlLines(io.BytesIO(data), offset, 0, len(data), max_record, chunk_bytes=chunk)


def test_complete_lines_carry_offsets_and_unfinished_tail_stays_pending() -> None:
    data = b'{"a":1}\n{"b":22}\n{"c":'
    lines = _read(data)
    got = [(line.offset, line.line_no, line.data) for line in lines]
    assert got == [(0, 1, b'{"a":1}'), (8, 2, b'{"b":22}')]
    assert (lines.end_offset, lines.pending_bytes, lines.line_no) == (17, 5, 2)


def test_reading_resumes_from_an_offset_and_line_number() -> None:
    data = b'{"a":1}\n{"b":22}\n'
    lines = JsonlLines(io.BytesIO(data), 8, 1, len(data), 100)
    assert [(line.offset, line.line_no, line.data) for line in lines] == [(8, 2, b'{"b":22}')]
    assert lines.end_offset == 17


def test_oversized_line_is_reported_without_content_and_next_line_is_read() -> None:
    data = b"x" * 30 + b"\n" + b'{"ok":1}\n'
    lines = _read(data, max_record=10)
    got = [(line.offset, line.size, line.data) for line in lines]
    assert got == [(0, 30, None), (31, 8, b'{"ok":1}')]
    assert lines.end_offset == 40


def test_reading_stops_at_the_observed_size() -> None:
    data = b'{"a":1}\n{"b":2}\n'
    lines = JsonlLines(io.BytesIO(data), 0, 0, 10, 100)
    assert [line.data for line in lines] == [b'{"a":1}']
    assert (lines.end_offset, lines.pending_bytes) == (8, 2)


def test_empty_and_crlf_lines_keep_their_bytes() -> None:
    lines = _read(b'\n{"a":1}\r\n')
    assert [line.data for line in lines] == [b"", b'{"a":1}\r']

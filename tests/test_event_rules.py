from datetime import datetime

from event_rules import current_source_format, within_case_clock


SOURCE = {"case_clock": {"date": "2026-11-15", "timezone": "Europe/Amsterdam"},
          "files": [{"source_id": "registers", "http_last_modified": None}]}


def test_case_clock_uses_local_end_of_day():
    assert within_case_clock(datetime.fromisoformat("2026-11-15T22:59:59"), SOURCE)
    assert not within_case_clock(datetime.fromisoformat("2026-11-15T23:00:00"), SOURCE)
    assert not within_case_clock(datetime.fromisoformat("2026-11-16T00:00:00"), SOURCE)
    assert not within_case_clock(None, SOURCE)


def test_current_manifest_marker_is_explicit():
    assert current_source_format(SOURCE)
    assert not current_source_format({"files": [{"source_id": "registers", "version": None}]})

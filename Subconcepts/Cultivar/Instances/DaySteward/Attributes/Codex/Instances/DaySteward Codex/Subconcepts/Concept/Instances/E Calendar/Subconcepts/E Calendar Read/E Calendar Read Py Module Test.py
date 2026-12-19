from datetime import datetime, timezone

import pytest

import e_calendar_read_py_module

_START = datetime(2026, 11, 10)
_END = datetime(2026, 11, 13)


def _feed(*events: str) -> bytes:
	parts = ["BEGIN:VCALENDAR", "VERSION:2.0"]
	for event in events:
		parts.extend(["BEGIN:VEVENT", event, "END:VEVENT"])
	return "\n".join([*parts, "END:VCALENDAR", ""]).encode()


def test_a_move_keeps_the_original_identity_inside_the_feed() -> None:
	events, unreadable = e_calendar_read_py_module.read_icalendar(
		_feed(
			"UID:call\nSUMMARY:Call\nDTSTART:20261110T123000\nRRULE:FREQ=DAILY;COUNT=2",
			"UID:call\nSUMMARY:Later\nRECURRENCE-ID:20261111T123000\nDTSTART:20261111T130000",
		),
		start=_START,
		end=_END,
	)
	assert not unreadable
	assert [(row["identity"], row["starts_at"]) for row in events] == [
		("call\n2026-11-10T12:30:00", "2026-11-10T12:30:00"),
		("call\n2026-11-11T12:30:00", "2026-11-11T13:00:00"),
	]
	assert all("key" not in row and "held" not in row for row in events)


def test_a_partial_read_distinguishes_an_omission_from_an_empty_span() -> None:
	events, unreadable = e_calendar_read_py_module.read_icalendar(
		_feed(
			"UID:prior\nDTSTART;VALUE=DATE:20261109",
			"UID:all-day\nDTSTART;VALUE=DATE:20261110",
			"UID:future\nDTSTART;VALUE=DATE:20261113",
			"UID:missing\nSUMMARY:Missing",
		),
		start=_START,
		end=_END,
	)
	assert [(row["identity"], row["ends_at"]) for row in events] == [("all-day", "2026-11-11T00:00:00")]
	assert unreadable == [{"title": "Missing", "starts_at": None, "why": "It holds no start."}]


@pytest.mark.parametrize("end", [_START, _END.replace(tzinfo=timezone.utc)])
def test_the_span_is_local_and_increasing(end) -> None:
	with pytest.raises(ValueError, match="span"):
		e_calendar_read_py_module.read_icalendar(_feed(), start=_START, end=end)


def test_an_invalid_feed_is_refused_without_echoing_it() -> None:
	with pytest.raises(ValueError, match="iCalendar") as raised:
		e_calendar_read_py_module.read_icalendar(b"private contents", start=_START, end=_END)
	assert "private" not in str(raised.value)

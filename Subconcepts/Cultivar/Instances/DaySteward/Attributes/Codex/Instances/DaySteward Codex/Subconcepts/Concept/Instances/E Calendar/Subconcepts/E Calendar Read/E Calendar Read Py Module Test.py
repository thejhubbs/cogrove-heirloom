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
def test_the_span_uses_the_host_clock_and_must_increase(end) -> None:
	with pytest.raises(ValueError, match="span.*machine running read_icalendar"):
		e_calendar_read_py_module.read_icalendar(_feed(), start=_START, end=end)


def test_an_invalid_feed_is_refused_without_echoing_it() -> None:
	with pytest.raises(ValueError, match="iCalendar") as raised:
		e_calendar_read_py_module.read_icalendar(b"private contents", start=_START, end=_END)
	assert "private" not in str(raised.value)


@pytest.mark.parametrize("bad", [
	"DTSTART:broken",
	"DTSTART:20261110T090000\nDTSTART:20261111T090000",
	"DTSTART;TZID=Example/Unknown:20261110T090000",
	"DTSTART;VALUE=DATE:20261110\nDTEND:20261110T140000",
	"DTSTART:20261110T090000\nDTEND:20261110T080000",
	"DTSTART:20261110T090000\nDURATION:-PT1H",
])
def test_one_invalid_time_leaves_other_occurrences_readable(bad) -> None:
	events, unreadable = e_calendar_read_py_module.read_icalendar(
		_feed(f"UID:bad\nSUMMARY:Bad time\n{bad}", "UID:valid\nDTSTART:20261111T090000"), start=_START, end=_END
	)
	assert [event["identity"] for event in events] == ["valid"]
	assert [item["title"] for item in unreadable] == ["Bad time"]
	assert unreadable[0]["why"]


def test_a_broken_exception_does_not_restore_the_time_it_was_meant_to_replace() -> None:
	events, unreadable = e_calendar_read_py_module.read_icalendar(
		_feed(
			"UID:call\nDTSTART:20261110T090000\nRRULE:FREQ=DAILY;COUNT=2",
			"UID:call\nRECURRENCE-ID:20261111T090000\nSUMMARY:Moved\nDTSTART:bad",
		),
		start=_START,
		end=_END,
	)
	assert not events
	assert [item["title"] for item in unreadable] == ["Moved"]
	assert unreadable[0]["starts_at"] is None

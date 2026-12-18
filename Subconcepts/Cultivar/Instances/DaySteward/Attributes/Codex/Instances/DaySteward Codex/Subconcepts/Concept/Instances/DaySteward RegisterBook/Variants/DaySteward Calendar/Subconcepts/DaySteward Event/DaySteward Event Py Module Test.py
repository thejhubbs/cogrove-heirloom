import time
from datetime import datetime

import pytest

import daysteward_event_py_module


def _event(**values) -> dict:
	return {"key": "k1", "title": "Standup", "starts_at": "2026-11-10T15:00:00", **values}


@pytest.fixture
def five_hours_behind_utc(monkeypatch):
	monkeypatch.setenv("TZ", "EST5")
	time.tzset()
	yield
	monkeypatch.undo()
	time.tzset()


@pytest.mark.parametrize(
	"raw",
	["2026-11-10T15:00", "2026-11-10 15:00:00", "2026-11-10T15:00:00.750", " 2026-11-10T15:00:00 "],
)
def test_a_time_is_held_to_the_second_however_it_is_spelled(raw) -> None:
	assert daysteward_event_py_module.stored_values({"starts_at": raw}) == {"starts_at": "2026-11-10T15:00:00"}


def test_a_bare_date_is_held_at_its_midnight() -> None:
	assert daysteward_event_py_module.stored_values({"starts_at": "2026-11-10"}) == {"starts_at": "2026-11-10T00:00:00"}


def test_a_zoned_time_moves_to_machine_local_time(five_hours_behind_utc) -> None:
	stored = daysteward_event_py_module.stored_values({"starts_at": "2026-11-10T15:00:00Z", "ends_at": "2026-11-10T17:30:00+01:00"})
	assert stored == {"starts_at": "2026-11-10T10:00:00", "ends_at": "2026-11-10T11:30:00"}


@pytest.mark.parametrize("raw", ["next Tuesday", "", 1794322800, ["2026-11-10"]])
def test_a_time_that_is_not_iso_text_is_refused(raw) -> None:
	with pytest.raises(ValueError, match="starts_at"):
		daysteward_event_py_module.stored_values({"starts_at": raw})


def test_true_and_false_are_held_as_the_database_table_holds_them() -> None:
	stored = daysteward_event_py_module.stored_values({"all_day": True, "attending": None, "cancelled": False})
	assert stored == {"all_day": 1, "attending": None, "cancelled": 0}
	with pytest.raises(ValueError, match="attending"):
		daysteward_event_py_module.stored_values({"attending": "maybe"})


@pytest.mark.parametrize("missing", ["key", "title", "starts_at"])
def test_an_event_missing_what_every_event_holds_is_refused(missing) -> None:
	event = _event()
	del event[missing]
	with pytest.raises(ValueError, match=missing):
		daysteward_event_py_module.checked_event(event)
	with pytest.raises(ValueError, match=missing):
		daysteward_event_py_module.checked_event(_event(**{missing: None}))


def test_a_blank_title_is_refused() -> None:
	with pytest.raises(ValueError, match="title"):
		daysteward_event_py_module.checked_event(_event(title="   "))


def test_an_event_is_neither_all_day_nor_cancelled_unless_it_says_so() -> None:
	event = daysteward_event_py_module.checked_event(_event(cancelled=None))
	assert (event["all_day"], event["cancelled"]) == (0, 0)


def test_an_all_day_event_given_no_end_ends_at_the_next_midnight() -> None:
	event = daysteward_event_py_module.checked_event(_event(starts_at="2026-11-10", all_day=True))
	assert (event["starts_at"], event["ends_at"]) == ("2026-11-10T00:00:00", "2026-11-11T00:00:00")


def test_an_all_day_event_keeps_the_end_it_is_given() -> None:
	event = daysteward_event_py_module.checked_event(_event(starts_at="2026-11-10", ends_at="2026-11-13", all_day=True))
	assert event["ends_at"] == "2026-11-13T00:00:00"


@pytest.mark.parametrize(
	"times",
	[{"starts_at": "2026-11-10T09:30:00"}, {"starts_at": "2026-11-10", "ends_at": "2026-11-11T17:00:00"}],
)
def test_an_all_day_event_refuses_a_time_of_day(times) -> None:
	with pytest.raises(ValueError, match="all-day"):
		daysteward_event_py_module.checked_event(_event(all_day=True, **times))


def test_an_all_day_event_covers_at_least_its_first_day() -> None:
	with pytest.raises(ValueError, match="before it starts"):
		daysteward_event_py_module.checked_event(_event(starts_at="2026-11-10", ends_at="2026-11-10", all_day=True))


def test_an_event_that_ends_before_it_starts_is_refused() -> None:
	with pytest.raises(ValueError, match="before it starts"):
		daysteward_event_py_module.checked_event(_event(ends_at="2026-11-10T14:59:59"))
	assert daysteward_event_py_module.checked_event(_event(ends_at="2026-11-10T15:00:00"))["ends_at"] == "2026-11-10T15:00:00"


def test_a_cancelled_event_is_never_attending() -> None:
	with pytest.raises(ValueError, match="never Attending"):
		daysteward_event_py_module.checked_event(_event(cancelled=True, attending=True))
	assert daysteward_event_py_module.checked_event(_event(cancelled=True, attending=False))["cancelled"] == 1


def test_an_event_has_ended_once_its_end_is_reached() -> None:
	event = daysteward_event_py_module.checked_event(_event(ends_at="2026-11-10T16:00:00"))
	assert not daysteward_event_py_module.has_ended(event, now=datetime(2026, 11, 10, 15, 59, 59))
	assert daysteward_event_py_module.has_ended(event, now=datetime(2026, 11, 10, 16, 0, 0))


def test_an_event_with_no_end_ends_as_it_starts() -> None:
	event = daysteward_event_py_module.checked_event(_event(ends_at=None))
	assert not daysteward_event_py_module.has_ended(event, now=datetime(2026, 11, 10, 14, 59, 59))
	assert daysteward_event_py_module.has_ended(event, now=datetime(2026, 11, 10, 15, 0, 0))


def test_a_source_keys_the_same_event_the_same_way_at_every_read() -> None:
	key = daysteward_event_py_module.source_key("Team Calendar", identity="uid-1\n2026-11-10T15:00:00")
	assert key == daysteward_event_py_module.source_key("Team Calendar", identity="uid-1\n2026-11-10T15:00:00")
	assert len(key) == 16 and int(key, 16) >= 0


def test_a_key_tells_one_source_and_one_event_from_another() -> None:
	key = daysteward_event_py_module.source_key("Team Calendar", identity="uid-1")
	assert key != daysteward_event_py_module.source_key("Town Pool", identity="uid-1")
	assert key != daysteward_event_py_module.source_key("Team Calendar", identity="uid-2")


@pytest.mark.parametrize("source, identity", [("", "uid-1"), ("Team Calendar", " "), (None, "uid-1")])
def test_a_key_needs_its_source_and_its_identity(source, identity) -> None:
	with pytest.raises(ValueError, match="A key is made from"):
		daysteward_event_py_module.source_key(source, identity=identity)


def test_one_time_is_stored_as_any_time_of_the_calendar_is(five_hours_behind_utc) -> None:
	assert daysteward_event_py_module.stored_time("fires_at", raw="2026-11-10T15:00:00Z") == "2026-11-10T10:00:00"
	assert daysteward_event_py_module.stored_time("fires_at", raw="2026-11-10") == "2026-11-10T00:00:00"


@pytest.mark.parametrize("raw", ["Tuesday at three", "", None, 1762786800])
def test_a_time_that_is_not_iso_text_is_refused_by_its_column(raw) -> None:
	with pytest.raises(ValueError, match="`fires_at` takes an ISO-8601 time as text"):
		daysteward_event_py_module.stored_time("fires_at", raw=raw)

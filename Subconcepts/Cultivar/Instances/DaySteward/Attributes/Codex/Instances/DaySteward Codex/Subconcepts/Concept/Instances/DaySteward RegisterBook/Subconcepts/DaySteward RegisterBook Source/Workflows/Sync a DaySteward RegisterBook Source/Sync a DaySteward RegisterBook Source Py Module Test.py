import json
from datetime import datetime
from functools import cache
from pathlib import Path

import pytest

import py_bootstrap

import artifact_history_py_module
import version_control_py_module
import version_control_repository_py_module
import daysteward_event_py_module
import daysteward_registerbook_source_py_module
import daysteward_reminder_py_module
import insert_a_daysteward_event_py_module
import localdb_connection_py_module
import grovedb_get_list_py_module
import grovedb_migrate_py_module
import sync_a_daysteward_registerbook_source_py_module
import sync_a_daysteward_registerbook_source_py_script
import update_a_daysteward_event_py_module

SOURCE = "Team Calendar"
NOW = datetime(2026, 11, 10, 9, 0, 0)
LATER = datetime(2026, 11, 10, 13, 0, 0)

_RECORD = """# Team Calendar

A team's published calendar.

---

## Address

https://example.test/team.ics
"""


@cache
def _schemas() -> dict[str, dict]:
	# The update a close writes through removes an event's reminders, so the
	# database holds their `@Database Table` too.
	held = localdb_connection_py_module.collect_database_table_metadata()
	return {
		database_table: held[database_table]
		for database_table in (daysteward_event_py_module.DATABASE_TABLE, daysteward_reminder_py_module.DATABASE_TABLE)
	}


@pytest.fixture(autouse=True)
def clock(tmp_path, monkeypatch) -> dict:
	schemas = _schemas()
	monkeypatch.setattr(localdb_connection_py_module, "DEFAULT_DB_PATH", tmp_path / "localdb.db")
	monkeypatch.setattr(localdb_connection_py_module, "collect_database_table_metadata", lambda: schemas)
	grovedb_migrate_py_module.migrate()
	clock = {"now": NOW}
	monkeypatch.setattr(sync_a_daysteward_registerbook_source_py_module, "_now", lambda: clock["now"])
	monkeypatch.setattr(update_a_daysteward_event_py_module, "_now", lambda: clock["now"])
	monkeypatch.setattr(sync_a_daysteward_registerbook_source_py_module, "_grove_folder_root", lambda: tmp_path)
	return clock


@pytest.fixture(autouse=True)
def record(tmp_path, monkeypatch) -> dict:
	version_control_repository_py_module.start_repository("dev", root=tmp_path)
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", tmp_path)
	rel = f"{py_bootstrap.CULTIVAR_INSTANCES}/DaySteward/Artifacts/{SOURCE}/{SOURCE}.mdai"
	path = tmp_path / rel
	path.parent.mkdir(parents=True)
	path.write_text(_RECORD, encoding="utf-8")
	artifact_history_py_module.commit_paths([rel], message="Set up a calendar")
	held = {"name": SOURCE, "kind": "DaySteward Feed Source", "path": rel}

	def _record(source: str) -> dict:
		if source.strip().casefold() != SOURCE.casefold():
			raise ValueError(f"No source is named {source!r}. The sources, by name: {SOURCE}.")
		return held

	monkeypatch.setattr(daysteward_registerbook_source_py_module, "record", _record)
	return held


def _rows() -> list[dict]:
	return grovedb_get_list_py_module.get_list(
		database_table=daysteward_event_py_module.DATABASE_TABLE, limit=0, order_by={"column": "starts_at"}
	)


def _stored(key: str) -> dict:
	(row,) = grovedb_get_list_py_module.get_list(
		database_table=daysteward_event_py_module.DATABASE_TABLE, filter={"key": key}
	)
	return row


def _held(key: str, *, source: str | None = SOURCE, **values) -> dict:
	return insert_a_daysteward_event_py_module.insert_event(
		{
			"key": key,
			"source": source,
			"title": "Standup",
			"starts_at": "2026-11-11T15:00:00",
			"ends_at": "2026-11-11T15:30:00",
			**values,
		}
	)


def _occurrence(key: str, **values) -> dict:
	return {
		"key": key,
		"title": "Standup",
		"starts_at": "2026-11-11T15:00:00",
		"ends_at": "2026-11-11T15:30:00",
		"all_day": False,
		"location": None,
		"cancelled": False,
		"description": "Each morning.",
		"repeats": True,
		"held": False,
		**values,
	}


def _path(tmp_path) -> Path:
	record = daysteward_registerbook_source_py_module.record(SOURCE)
	path = tmp_path / daysteward_registerbook_source_py_module.read_file_path(record)
	path.parent.mkdir(parents=True, exist_ok=True)
	return path


def _file(tmp_path, *, events: object, **held) -> None:
	# What the `@Py Script` of the source's kind writes as it reads.
	whole = {
		"source": SOURCE,
		"read_at": "2026-11-10T09:00:05",
		"from": "2026-11-10T00:00:00",
		"to": "2026-12-10T00:00:00",
		"events": events,
		**held,
	}
	_path(tmp_path).write_text(json.dumps(whole), encoding="utf-8")


def _counts(result: dict) -> tuple[int, int, int]:
	return (result["inserted"], result["updated"], result["cancelled"])


def test_a_read_opens_with_its_record_and_the_time_it_began(record) -> None:
	commit = artifact_history_py_module.snapshot().commit
	opened = sync_a_daysteward_registerbook_source_py_module.open_read(" team calendar ")
	assert opened == {
		"source": SOURCE,
		"kind": "DaySteward Feed Source",
		"record": record["path"],
		"commit": commit,
		"sync_state": {
			"last_successful_read": None,
			"last_error": None,
			"last_error_at": None,
			"read_began": "2026-11-10T09:00:00",
		},
		"events": [],
	}
	assert daysteward_registerbook_source_py_module.sync_state(record) == opened["sync_state"]


def test_a_read_opens_beside_what_the_calendar_holds_from_its_source_still_to_end() -> None:
	_held("thu", starts_at="2026-11-12T15:00:00", ends_at="2026-11-12T15:30:00")
	_held("wed")
	_held("now", starts_at="2026-11-10T08:00:00", ends_at="2026-11-10T09:30:00")
	_held("ended", starts_at="2026-11-10T08:00:00", ends_at="2026-11-10T09:00:00")
	_held("other", source="Town Pool")
	_held("own", source=None)
	assert [event["key"] for event in sync_a_daysteward_registerbook_source_py_module.open_read(SOURCE)["events"]] == ["now", "wed", "thu"]
	assert sync_a_daysteward_registerbook_source_py_module.open_read(SOURCE)["events"][1] == _stored("wed")


def test_a_name_no_record_holds_opens_nothing() -> None:
	with pytest.raises(ValueError, match="No source is named 'Gym'"):
		sync_a_daysteward_registerbook_source_py_module.open_read("Gym")


def test_a_read_closes_only_once_it_is_open(tmp_path, record) -> None:
	_file(tmp_path, events=[_occurrence("a")])
	for read in ({"land": [{"key": "a"}]}, []):
		with pytest.raises(ValueError, match="No read of Team Calendar is open"):
			sync_a_daysteward_registerbook_source_py_module.close_read(SOURCE, read=read)
	assert _rows() == []
	assert daysteward_registerbook_source_py_module.sync_state(record)["last_successful_read"] is None


def test_a_read_that_found_nothing_closes_and_is_the_last_successful_read(clock) -> None:
	sync_a_daysteward_registerbook_source_py_module.open_read(SOURCE)
	clock["now"] = LATER
	assert sync_a_daysteward_registerbook_source_py_module.close_read(SOURCE, read={}) == {
		"source": SOURCE,
		"inserted": 0,
		"updated": 0,
		"cancelled": 0,
		"sync_state": {
			"last_successful_read": "2026-11-10T09:00:00",
			"last_error": None,
			"last_error_at": None,
			"read_began": None,
		},
	}


def test_a_read_that_closes_clears_the_error_of_the_one_before(clock, record) -> None:
	sync_a_daysteward_registerbook_source_py_module.fail_read(SOURCE, error="No answer.")
	clock["now"] = LATER
	sync_a_daysteward_registerbook_source_py_module.open_read(SOURCE)
	state = sync_a_daysteward_registerbook_source_py_module.close_read(SOURCE, read={"land": [], "events": None})["sync_state"]
	assert (state["last_successful_read"], state["last_error"]) == ("2026-11-10T13:00:00", None)
	assert daysteward_registerbook_source_py_module.sync_state(record) == state


def test_an_occurrence_that_lands_is_unapproved_with_its_source_batch_and_trouble(tmp_path) -> None:
	sync_a_daysteward_registerbook_source_py_module.open_read(SOURCE)
	_file(tmp_path, events=[_occurrence("a", location="Room 2"), _occurrence("b")])
	read = {"land": [{"key": "a", "batch": "standups", "trouble": "No end given."}]}
	assert _counts(sync_a_daysteward_registerbook_source_py_module.close_read(SOURCE, read=read)) == (1, 0, 0)
	(row,) = _rows()
	assert (row["key"], row["source"], row["attending"]) == ("a", SOURCE, None)
	assert (row["title"], row["starts_at"], row["ends_at"]) == (
		"Standup",
		"2026-11-11T15:00:00",
		"2026-11-11T15:30:00",
	)
	assert (row["location"], row["batch"], row["trouble"]) == ("Room 2", "standups", "No end given.")
	assert (row["all_day"], row["cancelled"]) == (0, 0)


def test_a_land_key_the_file_does_not_hold_refuses_the_whole_read(tmp_path, record) -> None:
	sync_a_daysteward_registerbook_source_py_module.open_read(SOURCE)
	_file(tmp_path, events=[_occurrence("a")])
	read = {"land": [{"key": "a"}, {"key": "nope"}, {"key": "nada"}]}
	with pytest.raises(ValueError, match="no event keyed nope, nada"):
		sync_a_daysteward_registerbook_source_py_module.close_read(SOURCE, read=read)
	assert _rows() == []
	assert daysteward_registerbook_source_py_module.sync_state(record)["read_began"] == "2026-11-10T09:00:00"


def test_land_needs_a_read_file_written_during_the_read(tmp_path, clock, record) -> None:
	clock["now"] = LATER
	sync_a_daysteward_registerbook_source_py_module.open_read(SOURCE)
	said = "none of Team Calendar was written during this read. Read the source again"
	with pytest.raises(ValueError, match=said):
		sync_a_daysteward_registerbook_source_py_module.close_read(SOURCE, read={"land": [{"key": "a"}]})
	_file(tmp_path, events=[_occurrence("a")])
	with pytest.raises(ValueError, match=said):
		sync_a_daysteward_registerbook_source_py_module.close_read(SOURCE, read={"land": [{"key": "a"}]})
	assert _rows() == []
	assert daysteward_registerbook_source_py_module.sync_state(record)["read_began"] == "2026-11-10T13:00:00"


@pytest.mark.parametrize(
	"item, said",
	[("a", "names a `key`"), ({"batch": "x"}, "names a `key`"), ({"key": "a", "attending": True}, "not `attending`")],
)
def test_each_of_land_is_a_key_with_its_batch_and_trouble(item, said, tmp_path) -> None:
	sync_a_daysteward_registerbook_source_py_module.open_read(SOURCE)
	_file(tmp_path, events=[_occurrence("a")])
	with pytest.raises(ValueError, match=said):
		sync_a_daysteward_registerbook_source_py_module.close_read(SOURCE, read={"land": [item]})
	assert _rows() == []


def test_a_read_that_lands_nothing_still_takes_in_the_file_written_during_it(tmp_path, record) -> None:
	_held("moved", attending=True)
	_held("gone", starts_at="2026-11-12T15:00:00", ends_at="2026-11-12T15:30:00")
	sync_a_daysteward_registerbook_source_py_module.open_read(SOURCE)
	moved = _occurrence("moved", starts_at="2026-11-11T16:00:00", ends_at="2026-11-11T16:30:00")
	# Written in the second the read opened.
	_file(tmp_path, events=[moved], read_at="2026-11-10T09:00:00")
	assert _counts(sync_a_daysteward_registerbook_source_py_module.close_read(SOURCE, read={})) == (0, 1, 1)
	assert (_stored("moved")["starts_at"], _stored("moved")["attending"]) == ("2026-11-11T16:00:00", None)
	assert _stored("gone")["cancelled"] == 1
	assert daysteward_registerbook_source_py_module.sync_state(record)["last_successful_read"] == "2026-11-10T09:00:00"


def test_a_held_event_the_file_gives_a_new_time_asks_the_user_again(tmp_path) -> None:
	_held("a", attending=True)
	sync_a_daysteward_registerbook_source_py_module.open_read(SOURCE)
	moved = _occurrence("a", starts_at="2026-11-11T16:00:00", ends_at="2026-11-11T16:30:00")
	_file(tmp_path, events=[moved])
	assert _counts(sync_a_daysteward_registerbook_source_py_module.close_read(SOURCE, read={})) == (0, 1, 0)
	row = _stored("a")
	assert (row["starts_at"], row["ends_at"], row["attending"]) == (
		"2026-11-11T16:00:00",
		"2026-11-11T16:30:00",
		None,
	)


def test_a_held_event_the_file_gives_a_new_title_keeps_the_answer(tmp_path) -> None:
	_held("a", attending=True)
	sync_a_daysteward_registerbook_source_py_module.open_read(SOURCE)
	_file(tmp_path, events=[_occurrence("a", title="Daily Standup", location="Room 2")])
	assert _counts(sync_a_daysteward_registerbook_source_py_module.close_read(SOURCE, read={})) == (0, 1, 0)
	row = _stored("a")
	assert (row["title"], row["location"], row["attending"]) == ("Daily Standup", "Room 2", 1)


def test_a_held_event_the_file_holds_as_it_stands_is_no_change(tmp_path) -> None:
	held = _held("a", attending=False)
	sync_a_daysteward_registerbook_source_py_module.open_read(SOURCE)
	_file(tmp_path, events=[_occurrence("a")])
	assert _counts(sync_a_daysteward_registerbook_source_py_module.close_read(SOURCE, read={})) == (0, 0, 0)
	assert _stored("a") == held


def test_a_land_key_the_calendar_holds_takes_the_batch_and_trouble_given(tmp_path) -> None:
	_held("a", attending=True)
	sync_a_daysteward_registerbook_source_py_module.open_read(SOURCE)
	_file(tmp_path, events=[_occurrence("a")])
	read = {"land": [{"key": "a", "batch": "standups"}]}
	assert _counts(sync_a_daysteward_registerbook_source_py_module.close_read(SOURCE, read=read)) == (0, 1, 0)
	(row,) = _rows()
	assert (row["batch"], row["attending"]) == ("standups", 1)


def test_an_unreadable_occurrence_cannot_cancel_a_saved_event_by_omission(tmp_path) -> None:
	_held("missing", attending=True)
	_held("seen")
	sync_a_daysteward_registerbook_source_py_module.open_read(SOURCE)
	_file(tmp_path, events=[_occurrence("seen", title="Revised")], unreadable=[{"title": "Unreadable"}])
	assert _counts(sync_a_daysteward_registerbook_source_py_module.close_read(SOURCE, read={})) == (0, 1, 0)
	assert _stored("seen")["title"] == "Revised"
	assert _stored("missing")["attending"] == 1
	assert _stored("missing")["cancelled"] == 0


def test_an_event_gone_from_the_file_inside_what_it_read_is_cancelled(tmp_path) -> None:
	_held("gone", attending=True, batch="standups")
	_held("kept", starts_at="2026-11-12T15:00:00", ends_at="2026-11-12T15:30:00")
	sync_a_daysteward_registerbook_source_py_module.open_read(SOURCE)
	_file(
		tmp_path,
		events=[_occurrence("kept", starts_at="2026-11-12T15:00:00", ends_at="2026-11-12T15:30:00")],
	)
	assert _counts(sync_a_daysteward_registerbook_source_py_module.close_read(SOURCE, read={})) == (0, 0, 1)
	row = _stored("gone")
	assert (row["cancelled"], row["attending"], row["batch"]) == (1, None, None)
	assert _stored("kept")["cancelled"] == 0


def test_an_event_gone_from_the_file_is_left_outside_what_it_read_or_once_ended(tmp_path) -> None:
	_held("beyond", starts_at="2026-12-10T00:00:00", ends_at="2026-12-10T01:00:00")
	_held("before", starts_at="2026-11-09T23:00:00", ends_at="2026-11-10T10:00:00")
	_held("ended", starts_at="2026-11-10T08:00:00", ends_at="2026-11-10T08:30:00")
	_held("cancelled", cancelled=True)
	_held("other", source="Town Pool")
	_held("own", source=None)
	before = _rows()
	sync_a_daysteward_registerbook_source_py_module.open_read(SOURCE)
	_file(tmp_path, events=[])
	assert _counts(sync_a_daysteward_registerbook_source_py_module.close_read(SOURCE, read={})) == (0, 0, 0)
	assert _rows() == before


def test_an_empty_file_where_events_are_still_to_come_refuses_the_read(tmp_path, record) -> None:
	_held("a", attending=True)
	_held("b", starts_at="2026-11-12T15:00:00", ends_at="2026-11-12T15:30:00")
	before = _rows()
	sync_a_daysteward_registerbook_source_py_module.open_read(SOURCE)
	_file(tmp_path, events=[])
	with pytest.raises(ValueError, match="read no events, where the calendar holds 2"):
		sync_a_daysteward_registerbook_source_py_module.close_read(SOURCE, read={})
	assert _rows() == before
	assert daysteward_registerbook_source_py_module.sync_state(record)["read_began"] == "2026-11-10T09:00:00"


def test_an_empty_file_cancels_each_event_the_read_names_in_cancelled(tmp_path) -> None:
	_held("a", attending=True)
	_held("b", starts_at="2026-11-12T15:00:00", ends_at="2026-11-12T15:30:00")
	sync_a_daysteward_registerbook_source_py_module.open_read(SOURCE)
	_file(tmp_path, events=[])
	with pytest.raises(ValueError, match="read no events"):
		sync_a_daysteward_registerbook_source_py_module.close_read(SOURCE, read={"cancelled": ["a"]})
	result = sync_a_daysteward_registerbook_source_py_module.close_read(SOURCE, read={"cancelled": ["a", "b"]})
	assert _counts(result) == (0, 0, 2)


def test_an_occurrence_the_file_marks_cancelled_cancels_the_held_event(tmp_path) -> None:
	_held("a", attending=True)
	sync_a_daysteward_registerbook_source_py_module.open_read(SOURCE)
	_file(tmp_path, events=[_occurrence("a", cancelled=True)])
	assert _counts(sync_a_daysteward_registerbook_source_py_module.close_read(SOURCE, read={})) == (0, 0, 1)
	assert (_stored("a")["cancelled"], _stored("a")["attending"]) == (1, None)


def test_a_file_written_before_the_read_opened_is_passed_over(tmp_path, clock, record) -> None:
	_held("gone")
	_file(tmp_path, events=[_occurrence("a")])
	clock["now"] = LATER
	sync_a_daysteward_registerbook_source_py_module.open_read(SOURCE)
	assert _counts(sync_a_daysteward_registerbook_source_py_module.close_read(SOURCE, read={})) == (0, 0, 0)
	assert [(row["key"], row["cancelled"]) for row in _rows()] == [("gone", 0)]
	assert daysteward_registerbook_source_py_module.sync_state(record)["last_successful_read"] == "2026-11-10T13:00:00"


def test_a_file_read_from_another_source_is_refused(tmp_path) -> None:
	sync_a_daysteward_registerbook_source_py_module.open_read(SOURCE)
	_file(tmp_path, events=[_occurrence("a")], source="Town Pool")
	with pytest.raises(ValueError, match="read from Town Pool, not from Team Calendar"):
		sync_a_daysteward_registerbook_source_py_module.close_read(SOURCE, read={})
	assert _rows() == []


@pytest.mark.parametrize(
	"events, held",
	[
		({"a": {}}, {}),
		([{"title": "Standup"}], {}),
		(["a"], {}),
		([], {"read_at": "this morning"}),
		([], {"to": None}),
		([], {"source": None}),
	],
)
def test_a_file_of_another_shape_is_refused(events, held, tmp_path, record) -> None:
	sync_a_daysteward_registerbook_source_py_module.open_read(SOURCE)
	_file(tmp_path, events=events, **held)
	with pytest.raises(ValueError, match="is not a read file. Read the source again"):
		sync_a_daysteward_registerbook_source_py_module.close_read(SOURCE, read={})
	assert daysteward_registerbook_source_py_module.sync_state(record)["read_began"] == "2026-11-10T09:00:00"


def test_a_file_that_is_not_json_is_refused(tmp_path) -> None:
	sync_a_daysteward_registerbook_source_py_module.open_read(SOURCE)
	_path(tmp_path).write_text('{"source": "Team Cal', encoding="utf-8")
	with pytest.raises(ValueError, match="is not a read file"):
		sync_a_daysteward_registerbook_source_py_module.close_read(SOURCE, read={})


def test_an_event_the_agent_read_lands_unapproved_keyed_from_its_source() -> None:
	sync_a_daysteward_registerbook_source_py_module.open_read(SOURCE)
	event = {"title": "Yoga", "starts_at": "2026-11-12T18:00", "batch": "yoga", "trouble": "No end shown."}
	assert _counts(sync_a_daysteward_registerbook_source_py_module.close_read(SOURCE, read={"events": [event]})) == (1, 0, 0)
	(row,) = _rows()
	assert row["key"] == daysteward_event_py_module.source_key(SOURCE, identity="Yoga\n2026-11-12T18:00:00")
	assert (row["source"], row["attending"], row["ends_at"]) == (SOURCE, None, None)
	assert (row["batch"], row["trouble"]) == ("yoga", "No end shown.")


def test_the_same_event_written_twice_is_one_row() -> None:
	event = {"title": "Yoga", "starts_at": "2026-11-12T18:00:00"}
	sync_a_daysteward_registerbook_source_py_module.open_read(SOURCE)
	read = {"events": [event, {**event, "starts_at": "2026-11-12T18:00", "location": "Hall"}]}
	assert _counts(sync_a_daysteward_registerbook_source_py_module.close_read(SOURCE, read=read)) == (1, 0, 0)
	assert [row["location"] for row in _rows()] == ["Hall"]
	sync_a_daysteward_registerbook_source_py_module.open_read(SOURCE)
	assert _counts(sync_a_daysteward_registerbook_source_py_module.close_read(SOURCE, read={"events": [{**event, "location": "Hall"}]})) == (0, 0, 0)
	sync_a_daysteward_registerbook_source_py_module.open_read(SOURCE)
	assert _counts(sync_a_daysteward_registerbook_source_py_module.close_read(SOURCE, read={"events": [{**event, "location": "Studio"}]})) == (0, 1, 0)
	assert [row["location"] for row in _rows()] == ["Studio"]


def test_an_event_the_agent_names_by_key_is_changed() -> None:
	_held("a", attending=True)
	sync_a_daysteward_registerbook_source_py_module.open_read(SOURCE)
	moved = {"key": "a", "starts_at": "2026-11-11T16:00:00", "ends_at": "2026-11-11T16:30:00"}
	assert _counts(sync_a_daysteward_registerbook_source_py_module.close_read(SOURCE, read={"events": [moved, {"key": "a"}]})) == (0, 1, 0)
	assert (_stored("a")["starts_at"], _stored("a")["attending"]) == ("2026-11-11T16:00:00", None)


@pytest.mark.parametrize(
	"read",
	[
		{"events": [{"key": "other", "title": "Mine now"}]},
		{"events": [{"key": "own", "cancelled": True}]},
		{"events": [{"key": "new", "title": "Yoga", "starts_at": "2026-11-12T18:00:00"}]},
		{"events": [{"key": ["own"], "title": "Yoga"}]},
		{"cancelled": ["other"]},
		{"cancelled": ["own"]},
		{"cancelled": [None]},
	],
)
def test_no_read_touches_an_event_another_source_or_the_user_made(read) -> None:
	_held("other", source="Town Pool")
	_held("own", source=None)
	before = _rows()
	sync_a_daysteward_registerbook_source_py_module.open_read(SOURCE)
	with pytest.raises(ValueError, match="No event from Team Calendar holds the key"):
		sync_a_daysteward_registerbook_source_py_module.close_read(SOURCE, read=read)
	assert _rows() == before


def test_a_new_event_whose_key_another_event_holds_is_refused(tmp_path) -> None:
	taken = daysteward_event_py_module.source_key(SOURCE, identity="Yoga\n2026-11-12T18:00:00")
	_held(taken, source=None)
	_held("a", source="Town Pool")
	before = _rows()
	sync_a_daysteward_registerbook_source_py_module.open_read(SOURCE)
	with pytest.raises(ValueError, match="belongs to an event Team Calendar did not write"):
		sync_a_daysteward_registerbook_source_py_module.close_read(
			SOURCE, read={"events": [{"title": "Yoga", "starts_at": "2026-11-12T18:00:00"}]}
		)
	_file(tmp_path, events=[_occurrence("a")])
	with pytest.raises(ValueError, match="belongs to an event Team Calendar did not write"):
		sync_a_daysteward_registerbook_source_py_module.close_read(SOURCE, read={"land": [{"key": "a"}]})
	assert _rows() == before


@pytest.mark.parametrize("column", ["attending", "source", "id", "colour"])
def test_an_event_gives_only_what_a_read_may_say_of_it(column) -> None:
	sync_a_daysteward_registerbook_source_py_module.open_read(SOURCE)
	event = {"title": "Yoga", "starts_at": "2026-11-12T18:00:00", column: 1}
	with pytest.raises(ValueError, match=f"not `{column}`"):
		sync_a_daysteward_registerbook_source_py_module.close_read(SOURCE, read={"events": [event]})
	assert _rows() == []


def test_an_event_a_rule_refuses_is_named_and_nothing_lands(tmp_path) -> None:
	held = _held("a", attending=True)
	sync_a_daysteward_registerbook_source_py_module.open_read(SOURCE)
	good = {"title": "Yoga", "starts_at": "2026-11-12T18:00:00"}
	_file(tmp_path, events=[_occurrence("a", title="Daily Standup"), _occurrence("b")])
	for bad, said in [
		({"title": "Fair", "starts_at": "2026-11-12T09:00:00", "all_day": True}, "The event 'Fair' is refused. An all-day"),
		({"starts_at": "2026-11-12T09:00:00"}, "is refused. An event needs a `title`"),
		({"title": "Fair", "starts_at": "Thursday"}, "The event 'Fair' is refused. `starts_at` takes"),
		({"title": "Fair", "starts_at": "2026-11-12", "batch": 5}, "The event 'Fair' is refused. `batch` takes text"),
		({"key": "a", "ends_at": "2026-11-01T00:00:00"}, "The event 'Daily Standup' is refused. The event would end"),
		({"key": "a", "title": None}, "is refused. An event needs a `title`"),
	]:
		read = {"land": [{"key": "b"}], "events": [good, bad]}
		with pytest.raises(ValueError, match=said):
			sync_a_daysteward_registerbook_source_py_module.close_read(SOURCE, read=read)
		assert _rows() == [held]


def test_a_file_occurrence_a_rule_refuses_is_named_and_nothing_lands(tmp_path) -> None:
	sync_a_daysteward_registerbook_source_py_module.open_read(SOURCE)
	_file(tmp_path, events=[_occurrence("a"), _occurrence("b", title="Fair", ends_at="2026-11-01T00:00:00")])
	with pytest.raises(ValueError, match="The event 'Fair' is refused"):
		sync_a_daysteward_registerbook_source_py_module.close_read(SOURCE, read={"land": [{"key": "a"}, {"key": "b"}]})
	assert _rows() == []


def test_each_key_of_the_cancelled_list_is_cancelled_unless_it_has_ended() -> None:
	_held("a", attending=True)
	ended = _held("ended", starts_at="2026-11-10T08:00:00", ends_at="2026-11-10T08:30:00")
	sync_a_daysteward_registerbook_source_py_module.open_read(SOURCE)
	assert _counts(sync_a_daysteward_registerbook_source_py_module.close_read(SOURCE, read={"cancelled": ["a", "ended"]})) == (0, 0, 1)
	assert (_stored("a")["cancelled"], _stored("a")["attending"]) == (1, None)
	assert _stored("ended") == ended


def test_a_key_the_file_holds_and_the_read_cancels_is_cancelled_once(tmp_path) -> None:
	_held("a", attending=False, cancelled=True)
	sync_a_daysteward_registerbook_source_py_module.open_read(SOURCE)
	_file(tmp_path, events=[_occurrence("a")])
	assert _counts(sync_a_daysteward_registerbook_source_py_module.close_read(SOURCE, read={"cancelled": ["a"]})) == (0, 0, 0)
	assert (_stored("a")["cancelled"], _stored("a")["attending"]) == (1, 0)


@pytest.mark.parametrize(
	"read, said",
	[
		([], "comes as an object, not a list"),
		({"lands": [], "when": "now"}, "not `lands`, `when`"),
		({"file": ".cache/read.json"}, "holds `land`, `events`, `cancelled`, not `file`"),
		({"events": {}}, "`events` takes a list"),
		({"cancelled": "a"}, "`cancelled` takes a list"),
		({"events": ["Yoga"]}, "Each of `events` is an object"),
	],
)
def test_a_read_of_another_shape_is_refused(read, said, record) -> None:
	sync_a_daysteward_registerbook_source_py_module.open_read(SOURCE)
	with pytest.raises(ValueError, match=said):
		sync_a_daysteward_registerbook_source_py_module.close_read(SOURCE, read=read)
	assert daysteward_registerbook_source_py_module.sync_state(record)["read_began"] == "2026-11-10T09:00:00"


def test_one_read_counts_what_it_put_changed_and_cancelled(tmp_path) -> None:
	_held("renamed", attending=True)
	_held("gone", starts_at="2026-11-13T15:00:00", ends_at="2026-11-13T15:30:00")
	_held("same", starts_at="2026-11-14T15:00:00", ends_at="2026-11-14T15:30:00")
	sync_a_daysteward_registerbook_source_py_module.open_read(SOURCE)
	_file(
		tmp_path,
		events=[
			_occurrence("renamed", title="Daily Standup"),
			_occurrence("same", starts_at="2026-11-14T15:00:00", ends_at="2026-11-14T15:30:00"),
			_occurrence("new", starts_at="2026-11-15T15:00:00", ends_at="2026-11-15T15:30:00"),
			_occurrence("unnamed", starts_at="2026-11-16T15:00:00", ends_at="2026-11-16T15:30:00"),
		],
	)
	read = {
		"land": [{"key": "new"}, {"key": "new", "batch": "standups"}],
		"events": [{"title": "Offsite", "starts_at": "2026-11-20", "all_day": True}],
	}
	result = sync_a_daysteward_registerbook_source_py_module.close_read(SOURCE, read=read)
	assert _counts(result) == (2, 1, 1)
	assert result["sync_state"]["last_successful_read"] == "2026-11-10T09:00:00"
	assert [row["key"] for row in _rows() if row["cancelled"]] == ["gone"]
	assert _stored("new")["batch"] == "standups"
	assert len(_rows()) == 5


def test_a_failed_read_is_noted_whether_or_not_a_read_is_open(clock, record) -> None:
	assert sync_a_daysteward_registerbook_source_py_module.fail_read(SOURCE, error="The feed gave\n`404`.") == {
		"source": SOURCE,
		"sync_state": {
			"last_successful_read": None,
			"last_error": "The feed gave '404'.",
			"last_error_at": "2026-11-10T09:00:00",
			"read_began": None,
		},
	}
	sync_a_daysteward_registerbook_source_py_module.open_read(SOURCE)
	sync_a_daysteward_registerbook_source_py_module.close_read(SOURCE, read={})
	clock["now"] = LATER
	sync_a_daysteward_registerbook_source_py_module.open_read(SOURCE)
	state = sync_a_daysteward_registerbook_source_py_module.fail_read(SOURCE, error="No answer.")["sync_state"]
	assert state == {
		"last_successful_read": "2026-11-10T09:00:00",
		"last_error": "No answer.",
		"last_error_at": "2026-11-10T13:00:00",
		"read_began": None,
	}
	assert daysteward_registerbook_source_py_module.sync_state(record) == state
	with pytest.raises(ValueError, match="says why it failed"):
		sync_a_daysteward_registerbook_source_py_module.fail_read(SOURCE, error=" ")


def test_a_check_refuses_what_a_close_would_and_writes_nothing(tmp_path, record) -> None:
	with pytest.raises(ValueError, match="No read of Team Calendar is open"):
		sync_a_daysteward_registerbook_source_py_module.check_read(SOURCE, read={})
	held = _held("a", attending=True)
	sync_a_daysteward_registerbook_source_py_module.open_read(SOURCE)
	_file(tmp_path, events=[_occurrence("a", title="Daily Standup"), _occurrence("b")])
	with pytest.raises(ValueError, match="no event keyed nope"):
		sync_a_daysteward_registerbook_source_py_module.check_read(SOURCE, read={"land": [{"key": "nope"}]})
	read = {"land": [{"key": "b", "batch": "standups"}]}
	assert sync_a_daysteward_registerbook_source_py_module.check_read(" team calendar ", read=read) == {"source": SOURCE}
	assert _rows() == [held]
	assert daysteward_registerbook_source_py_module.sync_state(record)["read_began"] == "2026-11-10T09:00:00"
	assert _counts(sync_a_daysteward_registerbook_source_py_module.close_read(SOURCE, read=read)) == (1, 1, 0)


def test_the_py_script_opens_checks_closes_and_fails_a_read(capsys, record) -> None:
	main = sync_a_daysteward_registerbook_source_py_script.main
	assert main(["--source", SOURCE, "--open"]) == 0
	opened = json.loads(capsys.readouterr().out)
	assert (opened["source"], opened["record"], opened["events"]) == (SOURCE, record["path"], [])
	read = json.dumps({"events": [{"title": "Yoga", "starts_at": "2026-11-12T18:00:00"}]})
	assert main(["--source", SOURCE, "--check", read]) == 0
	assert json.loads(capsys.readouterr().out) == {"source": SOURCE}
	assert _rows() == []
	assert main(["--source", SOURCE, "--read", read]) == 0
	closed = json.loads(capsys.readouterr().out)
	assert (closed["inserted"], closed["updated"], closed["cancelled"]) == (1, 0, 0)
	assert closed["sync_state"]["last_successful_read"] == "2026-11-10T09:00:00"
	assert main(["--source", SOURCE, "--error", "No answer."]) == 0
	failed = json.loads(capsys.readouterr().out)
	assert failed == {"source": SOURCE, "sync_state": daysteward_registerbook_source_py_module.sync_state(record)}
	assert failed["sync_state"]["last_error"] == "No answer."


@pytest.mark.parametrize(
	"modes",
	[
		[],
		["--open", "--error", "No answer."],
		["--open", "--read", "{}"],
		["--read", "{}", "--error", "x"],
		["--open", "--check", "{}"],
		["--check", "{}", "--read", "{}"],
	],
)
def test_the_py_script_takes_exactly_one_of_open_check_read_and_error(modes, capsys, record) -> None:
	main = sync_a_daysteward_registerbook_source_py_script.main
	assert main(["--source", SOURCE, *modes]) == 1
	said = json.loads(capsys.readouterr().out)["error"]
	assert all(f"`--{mode}`" in said for mode in ("open", "check", "read", "error"))
	assert daysteward_registerbook_source_py_module.sync_state(record)["read_began"] is None


def test_the_py_script_exits_1_and_says_why_on_a_read_that_is_refused(capsys) -> None:
	main = sync_a_daysteward_registerbook_source_py_script.main
	for mode in ("--check", "--read"):
		assert main(["--source", SOURCE, mode, "{}"]) == 1
		assert "No read of Team Calendar is open" in json.loads(capsys.readouterr().out)["error"]
	assert main(["--source", "Gym", "--open"]) == 1
	assert "No source is named 'Gym'" in json.loads(capsys.readouterr().out)["error"]
	assert main(["--source", SOURCE, "--open"]) == 0
	capsys.readouterr()
	for mode in ("--check", "--read"):
		assert main(["--source", SOURCE, mode, json.dumps({"events": [{"title": "Yoga"}]})]) == 1
		assert "An event needs `starts_at`" in json.loads(capsys.readouterr().out)["error"]
	assert _rows() == []
	assert _rows() == []


def test_outside_identities_keep_simultaneous_events_distinct_through_a_move() -> None:
	sync = sync_a_daysteward_registerbook_source_py_module
	first = {"identity": "first", "title": "Call", "starts_at": "2026-11-12T18:00"}
	second = {**first, "identity": "second"}
	sync.open_read(SOURCE)
	assert _counts(sync.close_read(SOURCE, read={"events": [first, second]})) == (2, 0, 0)
	key = daysteward_event_py_module.source_key(SOURCE, identity="first")
	update_a_daysteward_event_py_module.update_event(key, changes={"attending": True})
	sync.open_read(SOURCE)
	moved = {**first, "starts_at": "2026-11-12T19:00", "title": "Later call"}
	sync.check_read(SOURCE, read={"events": [moved]})
	assert _stored(key)["attending"]
	assert _counts(sync.close_read(SOURCE, read={"events": [moved]})) == (0, 1, 0)
	assert _stored(key)["attending"] is None
	assert [row["title"] for row in _rows()] == ["Call", "Later call"]


@pytest.mark.parametrize("fields", [
	{"key": "held", "identity": "also"}, {"identity": " "}, {"identity": None}, {"identity": 1},
])
def test_an_ambiguous_or_invalid_outside_identity_is_refused(fields) -> None:
	sync = sync_a_daysteward_registerbook_source_py_module
	sync.open_read(SOURCE)
	with pytest.raises(ValueError, match="identity"):
		sync.close_read(SOURCE, read={"events": [{"title": "Call", "starts_at": "2026-11-12T18:00", **fields}]})
	assert _rows() == []


def test_an_open_read_blocked_by_a_draft_never_writes_calendar_rows(record, tmp_path, capsys) -> None:
	sync = sync_a_daysteward_registerbook_source_py_module
	sync.open_read(SOURCE)
	path = tmp_path / record["path"]
	path.write_text("A draft.", encoding="utf-8")
	read = {"events": [{"title": "Yoga", "starts_at": "2026-11-12T18:00"}]}
	for operation in (sync.check_read, sync.close_read):
		with pytest.raises(RuntimeError, match="Team Calendar.mdai"):
			operation(SOURCE, read=read)
	assert sync_a_daysteward_registerbook_source_py_script.main(["--source", SOURCE, "--open"]) == 1
	assert record["path"] in json.loads(capsys.readouterr().out)["error"]
	assert path.read_text(encoding="utf-8") == "A draft."
	assert daysteward_registerbook_source_py_module.sync_state(record)["read_began"] == NOW.isoformat()
	assert _rows() == []


def test_an_open_merge_blocks_a_read_before_it_writes_calendar_rows(record, monkeypatch) -> None:
	sync = sync_a_daysteward_registerbook_source_py_module
	sync.open_read(SOURCE)
	prior = artifact_history_py_module.snapshot()
	monkeypatch.setattr(version_control_py_module, "merge_in_progress", lambda **kwargs: True)
	read = {"events": [{"title": "Yoga", "starts_at": "2026-11-12T18:00"}]}
	for operation in (sync.check_read, sync.close_read):
		with pytest.raises(RuntimeError, match="merge is open.*Team Calendar.mdai"):
			operation(SOURCE, read=read)
	assert _rows() == []
	assert artifact_history_py_module.snapshot().commit == prior.commit
	assert daysteward_registerbook_source_py_module.sync_state(record)["read_began"] == NOW.isoformat()


def test_a_newer_source_commit_stops_a_close_before_it_writes_calendar_rows(record, tmp_path, monkeypatch) -> None:
	sync = sync_a_daysteward_registerbook_source_py_module
	sync.open_read(SOURCE)
	source = daysteward_registerbook_source_py_module
	state = source.sync_state
	path = tmp_path / record["path"]

	def _read_then_change(record: dict) -> dict:
		held = state(record)
		path.write_text(path.read_text(encoding="utf-8").replace("team.ics", "new.ics"), encoding="utf-8")
		artifact_history_py_module.commit_paths([record["path"]], message="Revise the calendar address")
		return held

	monkeypatch.setattr(source, "sync_state", _read_then_change)
	read = {"events": [{"title": "Yoga", "starts_at": "2026-11-12T18:00"}]}
	with pytest.raises(RuntimeError, match="Team Calendar.mdai changed since it was read"):
		sync.close_read(SOURCE, read=read)
	assert _rows() == []
	assert "new.ics" in artifact_history_py_module.snapshot().read_text(record["path"])
	assert state(record)["read_began"] == NOW.isoformat()

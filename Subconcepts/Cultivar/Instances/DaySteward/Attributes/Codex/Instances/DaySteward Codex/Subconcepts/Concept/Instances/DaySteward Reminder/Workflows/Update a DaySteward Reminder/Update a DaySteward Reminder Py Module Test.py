import json
from datetime import datetime
from functools import cache

import pytest

import daysteward_alert_py_module
import daysteward_event_py_module
import daysteward_reminder_py_module
import insert_a_daysteward_event_py_module
import insert_a_daysteward_reminder_py_module
import localdb_connection_py_module
import localdb_get_record_py_module
import localdb_migrate_py_module
import localdb_update_py_module
import update_a_daysteward_reminder_py_module
import update_a_daysteward_reminder_py_script

NOW = datetime(2026, 11, 10, 9, 0, 0)


@cache
def _schemas() -> dict[str, dict]:
	held = localdb_connection_py_module.collect_database_table_metadata()
	return {
		database_table: held[database_table]
		for database_table in (daysteward_event_py_module.DATABASE_TABLE, daysteward_reminder_py_module.DATABASE_TABLE)
	}


def _no_alert(alert: dict) -> dict:
	raise AssertionError("Changing a reminder shows no alert.")


@pytest.fixture(autouse=True)
def db(tmp_path, monkeypatch):
	schemas = _schemas()
	monkeypatch.setattr(localdb_connection_py_module, "DEFAULT_DB_PATH", tmp_path / "localdb.db")
	monkeypatch.setattr(localdb_connection_py_module, "collect_database_table_metadata", lambda: schemas)
	monkeypatch.setattr(insert_a_daysteward_reminder_py_module, "_now", lambda: NOW)
	monkeypatch.setattr(update_a_daysteward_reminder_py_module, "_now", lambda: NOW)
	monkeypatch.setattr(daysteward_alert_py_module, "fire_alert", _no_alert)
	localdb_migrate_py_module.migrate()


def _event(key: str = "k1", **values) -> dict:
	return insert_a_daysteward_event_py_module.insert_event(
		{
			"key": key,
			"title": "Standup",
			"starts_at": "2026-11-10T15:00:00",
			"ends_at": "2026-11-10T15:30:00",
			"attending": True,
			**values,
		}
	)


def _reminder(**values) -> dict:
	return insert_a_daysteward_reminder_py_module.insert_reminder(values)


def _update(reminder: dict, **changes) -> dict:
	return update_a_daysteward_reminder_py_module.update_reminder(reminder["id"], changes=changes)


def _stored(reminder: dict) -> dict:
	return localdb_get_record_py_module.get_record(
		database_table=daysteward_reminder_py_module.DATABASE_TABLE, id=reminder["id"]
	)


def _fire(reminder: dict) -> None:
	localdb_update_py_module.update(
		database_table=daysteward_reminder_py_module.DATABASE_TABLE,
		id=reminder["id"],
		row_dict={"fired_at": "2026-11-10T14:50:02"},
	)


def test_a_new_time_takes_the_place_of_the_one_the_reminder_holds() -> None:
	_event()
	reminder = _reminder(event_key="k1", minutes_before=10)
	assert _update(reminder, minutes_before=5)["fires_at"] == "2026-11-10T14:55:00"
	moved = _update(reminder, fires_at="2026-11-10T12:00")
	assert moved["fires_at"] == "2026-11-10T12:00:00"
	assert moved == _stored(reminder)


def test_words_given_are_kept_and_a_word_given_as_none_is_the_events_again() -> None:
	_event()
	reminder = _reminder(event_key="k1", minutes_before=10)
	worded = _update(reminder, title=" Call with Ada ", body="Bring the draft.")
	assert (worded["title"], worded["body"], worded["fires_at"]) == ("Call with Ada", "Bring the draft.", "2026-11-10T14:50:00")
	assert (_update(reminder, title=None)["title"], _stored(reminder)["body"]) == (None, "Bring the draft.")


def test_a_reminder_moves_to_another_event() -> None:
	_event()
	_event("k2", starts_at="2026-11-10T16:00:00", ends_at=None)
	reminder = _reminder(event_key="k1", minutes_before=10)
	moved = _update(reminder, event_key="k2", minutes_before=10)
	assert (moved["event_key"], moved["fires_at"]) == ("k2", "2026-11-10T15:50:00")


def test_a_reminder_with_no_event_keeps_its_own_title() -> None:
	reminder = _reminder(fires_at="2026-11-10T17:00", title="Call the dentist")
	assert _update(reminder, fires_at="2026-11-10T18:00")["title"] == "Call the dentist"
	with pytest.raises(ValueError, match="An alert needs a `title`"):
		_update(reminder, title=None)


def test_a_reminder_taken_from_its_event_needs_a_title_of_its_own() -> None:
	_event()
	reminder = _reminder(event_key="k1", minutes_before=10)
	with pytest.raises(ValueError, match="An alert needs a `title`"):
		_update(reminder, event_key=None)
	own = _update(reminder, event_key=None, title="Standup")
	assert (own["event_key"], own["fires_at"], own["title"]) == (None, "2026-11-10T14:50:00", "Standup")


@pytest.mark.parametrize(
	"changes, why",
	[
		({"minutes_before": -5}, "`minutes_before` takes a whole number of minutes, 0 or more"),
		({"fires_at": "2026-11-10T15:30:01"}, "after 'Standup' ends at 2026-11-10T15:30:00"),
		({"minutes_before": 5, "fires_at": "2026-11-10T14:00:00"}, "Give one of the two"),
		({"event_key": "k9"}, "No event holds the key 'k9'"),
		({"event_key": "k2"}, "Only an Attending event holds a reminder, and 'Review' is Unapproved"),
		({"opens": "Notes/Ada.mdai"}, "`opens` takes one link"),
		({"title": "  "}, "`title` takes text"),
		({"fired_at": None}, "not `fired_at`"),
	],
)
def test_a_change_that_insert_would_refuse_is_refused_and_nothing_is_written(changes, why) -> None:
	_event()
	_event("k2", title="Review", attending=None)
	reminder = _reminder(event_key="k1", minutes_before=10)
	with pytest.raises(ValueError, match=why):
		update_a_daysteward_reminder_py_module.update_reminder(reminder["id"], changes=changes)
	assert _stored(reminder) == reminder


def test_a_reminder_of_an_event_that_has_ended_is_not_changed(monkeypatch) -> None:
	_event()
	reminder = _reminder(event_key="k1", minutes_before=10)
	monkeypatch.setattr(update_a_daysteward_reminder_py_module, "_now", lambda: datetime(2026, 11, 10, 15, 30, 0))
	with pytest.raises(ValueError, match="'Standup' has ended"):
		_update(reminder, minutes_before=5)


def test_a_reminder_that_has_fired_is_not_changed() -> None:
	_event()
	reminder = _reminder(event_key="k1", minutes_before=10)
	_fire(reminder)
	fired = _stored(reminder)
	with pytest.raises(ValueError, match="fired at 2026-11-10T14:50:02, and a reminder fires once"):
		_update(reminder, minutes_before=5)
	assert _stored(reminder) == fired


def test_a_reminder_that_fires_as_it_is_changed_stays_as_it_fired(monkeypatch) -> None:
	_event()
	reminder = _reminder(event_key="k1", minutes_before=10)
	read = localdb_get_record_py_module.get_record

	def _read_then_fire(**arguments) -> dict:
		row = read(**arguments)
		_fire(reminder)
		return row

	monkeypatch.setattr(localdb_get_record_py_module, "get_record", _read_then_fire)
	with pytest.raises(ValueError, match="fired or was removed as the change reached it"):
		_update(reminder, minutes_before=5)
	monkeypatch.setattr(localdb_get_record_py_module, "get_record", read)
	assert (_stored(reminder)["fires_at"], _stored(reminder)["fired_at"]) == ("2026-11-10T14:50:00", "2026-11-10T14:50:02")


def test_a_change_onto_another_reminder_of_the_event_is_refused() -> None:
	_event()
	first = _reminder(event_key="k1", minutes_before=10)
	second = _reminder(event_key="k1", minutes_before=5)
	with pytest.raises(ValueError, match=f"Reminder {first['id']} is already set for that event at 2026-11-10T14:50:00"):
		_update(second, minutes_before=10)
	assert _stored(second) == second


def test_a_change_that_leaves_the_reminder_as_it_was_writes_nothing(monkeypatch) -> None:
	_event()
	reminder = _reminder(event_key="k1", minutes_before=10, title="Call with Ada")

	def _no_write(**arguments) -> int:
		raise AssertionError("A change that changes nothing writes nothing.")

	monkeypatch.setattr(localdb_update_py_module, "update_matching", _no_write)
	assert _update(reminder, fires_at="2026-11-10T14:50", title="Call with Ada") == reminder


def test_an_id_no_reminder_holds_is_refused() -> None:
	with pytest.raises(ValueError, match="No reminder holds the id 7"):
		update_a_daysteward_reminder_py_module.update_reminder(7, changes={"minutes_before": 5})


@pytest.mark.parametrize("changes, why", [({}, "Nothing to update"), ([], "not a list"), (None, "not a NoneType")])
def test_changes_come_as_an_object_that_names_something(changes, why) -> None:
	reminder = _reminder(fires_at="2026-11-10T17:00", title="Call the dentist")
	with pytest.raises(ValueError, match=why):
		update_a_daysteward_reminder_py_module.update_reminder(reminder["id"], changes=changes)


def test_the_py_script_prints_the_reminder_as_it_now_stands(capsys) -> None:
	_event()
	reminder = _reminder(event_key="k1", minutes_before=10)
	sent = json.dumps({"minutes_before": 5})
	assert update_a_daysteward_reminder_py_script.main(["--id", str(reminder["id"]), "--changes", sent]) == 0
	printed = json.loads(capsys.readouterr().out)
	assert printed == {"reminder": _stored(reminder)}
	assert printed["reminder"]["fires_at"] == "2026-11-10T14:55:00"


def test_the_py_script_exits_1_and_says_why_on_a_change_it_refuses(capsys) -> None:
	assert update_a_daysteward_reminder_py_script.main(["--id", "7", "--changes", json.dumps({"minutes_before": 5})]) == 1
	assert "No reminder holds the id 7" in json.loads(capsys.readouterr().out)["error"]

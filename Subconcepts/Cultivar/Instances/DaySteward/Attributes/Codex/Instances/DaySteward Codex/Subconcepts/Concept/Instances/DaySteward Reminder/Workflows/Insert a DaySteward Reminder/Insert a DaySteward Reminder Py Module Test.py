import json
import time
from datetime import datetime
from functools import cache

import pytest

import daysteward_alert_py_module
import daysteward_event_py_module
import daysteward_reminder_py_module
import insert_a_daysteward_event_py_module
import insert_a_daysteward_reminder_py_module
import insert_a_daysteward_reminder_py_script
import localdb_connection_py_module
import localdb_get_list_py_module
import localdb_migrate_py_module
import localdb_update_py_module

NOW = datetime(2026, 11, 10, 9, 0, 0)


@cache
def _schemas() -> dict[str, dict]:
	held = localdb_connection_py_module.collect_database_table_metadata()
	return {
		database_table: held[database_table]
		for database_table in (daysteward_event_py_module.DATABASE_TABLE, daysteward_reminder_py_module.DATABASE_TABLE)
	}


def _no_alert(alert: dict) -> dict:
	raise AssertionError("Setting a reminder shows no alert.")


@pytest.fixture(autouse=True)
def db(tmp_path, monkeypatch):
	schemas = _schemas()
	monkeypatch.setattr(localdb_connection_py_module, "DEFAULT_DB_PATH", tmp_path / "localdb.db")
	monkeypatch.setattr(localdb_connection_py_module, "collect_database_table_metadata", lambda: schemas)
	monkeypatch.setattr(insert_a_daysteward_reminder_py_module, "_now", lambda: NOW)
	monkeypatch.setattr(daysteward_alert_py_module, "fire_alert", _no_alert)
	localdb_migrate_py_module.migrate()


@pytest.fixture
def five_hours_behind_utc(monkeypatch):
	monkeypatch.setenv("TZ", "EST5")
	time.tzset()
	yield
	monkeypatch.undo()
	time.tzset()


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


def _rows() -> list[dict]:
	return localdb_get_list_py_module.get_list(
		database_table=daysteward_reminder_py_module.DATABASE_TABLE, limit=0, order_by={"column": "fires_at"}
	)


def test_code_works_out_the_time_from_the_events_start() -> None:
	_event()
	reminder = insert_a_daysteward_reminder_py_module.insert_reminder({"event_key": "k1", "minutes_before": 10})
	assert reminder["fires_at"] == "2026-11-10T14:50:00"
	assert (reminder["event_key"], reminder["fired_at"]) == ("k1", None)
	assert _rows() == [reminder]


def test_a_reminder_at_the_start_and_one_days_ahead_are_worked_out_the_same_way() -> None:
	_event()
	assert insert_a_daysteward_reminder_py_module.insert_reminder({"event_key": "k1", "minutes_before": 0})["fires_at"] == "2026-11-10T15:00:00"
	ahead = insert_a_daysteward_reminder_py_module.insert_reminder({"event_key": "k1", "minutes_before": 3 * 24 * 60})
	assert ahead["fires_at"] == "2026-11-07T15:00:00"


def test_an_events_reminder_holds_only_the_words_it_was_given() -> None:
	_event(location="Room 4")
	reminder = insert_a_daysteward_reminder_py_module.insert_reminder({"event_key": "k1", "minutes_before": 10})
	assert (reminder["title"], reminder["body"], reminder["opens"], reminder["buttons"]) == (None, None, None, None)
	titled = insert_a_daysteward_reminder_py_module.insert_reminder({"event_key": "k1", "minutes_before": 5, "title": "Call with Ada"})
	assert (titled["title"], titled["body"]) == ("Call with Ada", None)


def test_an_all_day_events_reminder_counts_back_from_the_midnight_it_starts_at() -> None:
	_event(starts_at="2026-11-12", ends_at=None, all_day=True)
	eve = insert_a_daysteward_reminder_py_module.insert_reminder({"event_key": "k1", "minutes_before": 6 * 60})
	assert eve["fires_at"] == "2026-11-11T18:00:00"
	morning = insert_a_daysteward_reminder_py_module.insert_reminder({"event_key": "k1", "fires_at": "2026-11-12T09:00"})
	assert morning["fires_at"] == "2026-11-12T09:00:00"


def test_an_alert_given_whole_is_kept_as_given() -> None:
	_event()
	reminder = insert_a_daysteward_reminder_py_module.insert_reminder(
		{
			"event_key": "k1",
			"minutes_before": 10,
			"title": " Call with Ada ",
			"body": "Bring the draft.",
			"opens": {"chat": "`@Walk a DaySteward Brief Skill`"},
			"buttons": [{"label": "Review", "opens": {"chat": "`@Walk a DaySteward Brief Skill`"}}],
		}
	)
	assert daysteward_reminder_py_module.stored_alert(reminder) == {
		"title": "Call with Ada",
		"body": "Bring the draft.",
		"opens": {"chat": "`@Walk a DaySteward Brief Skill`"},
		"buttons": [{"label": "Review", "opens": {"chat": "`@Walk a DaySteward Brief Skill`"}}],
	}


def test_an_events_reminder_may_take_a_time_of_its_own() -> None:
	_event()
	reminder = insert_a_daysteward_reminder_py_module.insert_reminder({"event_key": "k1", "fires_at": "2026-11-10T12:00"})
	assert (reminder["fires_at"], reminder["event_key"]) == ("2026-11-10T12:00:00", "k1")
	at_its_end = insert_a_daysteward_reminder_py_module.insert_reminder({"event_key": "k1", "fires_at": "2026-11-10T15:30:00"})
	assert at_its_end["fires_at"] == "2026-11-10T15:30:00"


def test_a_reminder_with_no_event_takes_a_time_and_a_title_of_its_own() -> None:
	reminder = insert_a_daysteward_reminder_py_module.insert_reminder({"fires_at": "2026-11-10 17:00", "title": "Call the dentist"})
	assert reminder["fires_at"] == "2026-11-10T17:00:00"
	assert (reminder["title"], reminder["body"], reminder["event_key"]) == ("Call the dentist", None, None)


def test_a_zoned_time_moves_to_machine_local_time(five_hours_behind_utc) -> None:
	reminder = insert_a_daysteward_reminder_py_module.insert_reminder({"fires_at": "2026-11-10T22:00:00Z", "title": "Call"})
	assert reminder["fires_at"] == "2026-11-10T17:00:00"


def test_a_time_already_past_is_kept_for_the_next_tick_to_fire() -> None:
	_event(starts_at="2026-11-10T09:05:00", ends_at="2026-11-10T09:30:00")
	assert insert_a_daysteward_reminder_py_module.insert_reminder({"event_key": "k1", "minutes_before": 10})["fires_at"] == "2026-11-10T08:55:00"


def test_the_same_reminder_set_twice_for_an_event_is_one_row() -> None:
	_event()
	first = insert_a_daysteward_reminder_py_module.insert_reminder({"event_key": "k1", "minutes_before": 10})
	again = insert_a_daysteward_reminder_py_module.insert_reminder({"event_key": "k1", "fires_at": "2026-11-10T14:50", "title": "Other words"})
	assert again == first
	assert len(_rows()) == 1


def test_a_reminder_that_has_fired_does_not_stand_in_for_a_new_one() -> None:
	_event()
	first = insert_a_daysteward_reminder_py_module.insert_reminder({"event_key": "k1", "minutes_before": 10})
	localdb_update_py_module.update(
		database_table=daysteward_reminder_py_module.DATABASE_TABLE,
		id=first["id"],
		row_dict={"fired_at": "2026-11-10T08:00:00"},
	)
	assert insert_a_daysteward_reminder_py_module.insert_reminder({"event_key": "k1", "minutes_before": 10})["id"] != first["id"]


def test_two_reminders_with_no_event_at_one_time_are_two_rows() -> None:
	insert_a_daysteward_reminder_py_module.insert_reminder({"fires_at": "2026-11-10T17:00", "title": "Call the dentist"})
	insert_a_daysteward_reminder_py_module.insert_reminder({"fires_at": "2026-11-10T17:00", "title": "Call the dentist"})
	assert len(_rows()) == 2


@pytest.mark.parametrize("answer, standing", [(None, "Unapproved"), (False, "Declined")])
def test_only_an_attending_event_holds_a_reminder(answer, standing) -> None:
	_event(attending=answer)
	with pytest.raises(ValueError, match=f"Only an Attending event holds a reminder, and 'Standup' is {standing}"):
		insert_a_daysteward_reminder_py_module.insert_reminder({"event_key": "k1", "minutes_before": 10})
	assert _rows() == []


def test_an_event_that_has_ended_takes_no_reminder() -> None:
	_event(starts_at="2026-11-10T08:00:00", ends_at="2026-11-10T08:30:00")
	with pytest.raises(ValueError, match="'Standup' has ended"):
		insert_a_daysteward_reminder_py_module.insert_reminder({"event_key": "k1", "minutes_before": 10})


@pytest.mark.parametrize("key", ["k9", "", 7])
def test_a_key_no_event_holds_is_refused(key) -> None:
	_event()
	with pytest.raises(ValueError, match="No event holds the key"):
		insert_a_daysteward_reminder_py_module.insert_reminder({"event_key": key, "minutes_before": 10})


@pytest.mark.parametrize(
	"times",
	[{}, {"minutes_before": 10, "fires_at": "2026-11-10T14:00:00"}, {"minutes_before": None}],
)
def test_an_events_reminder_takes_one_way_of_naming_its_time(times) -> None:
	_event()
	with pytest.raises(ValueError, match="Give one of the two"):
		insert_a_daysteward_reminder_py_module.insert_reminder({"event_key": "k1", **times})


@pytest.mark.parametrize("minutes", [-5, 1.5, "10", True])
def test_minutes_before_are_a_whole_number_from_zero(minutes) -> None:
	_event()
	with pytest.raises(ValueError, match="`minutes_before` takes a whole number of minutes, 0 or more"):
		insert_a_daysteward_reminder_py_module.insert_reminder({"event_key": "k1", "minutes_before": minutes})


def test_a_time_after_the_event_ends_is_refused() -> None:
	_event()
	with pytest.raises(ValueError, match="after 'Standup' ends at 2026-11-10T15:30:00"):
		insert_a_daysteward_reminder_py_module.insert_reminder({"event_key": "k1", "fires_at": "2026-11-10T15:30:01"})


def test_a_reminder_with_no_event_needs_its_own_time() -> None:
	with pytest.raises(ValueError, match="needs `fires_at`"):
		insert_a_daysteward_reminder_py_module.insert_reminder({"title": "Call the dentist"})
	with pytest.raises(ValueError, match="`minutes_before` counts back from an event's start"):
		insert_a_daysteward_reminder_py_module.insert_reminder({"title": "Call the dentist", "minutes_before": 10})
	with pytest.raises(ValueError, match="`fires_at` takes an ISO-8601 time as text"):
		insert_a_daysteward_reminder_py_module.insert_reminder({"title": "Call the dentist", "fires_at": "at five"})


def test_a_reminder_with_no_event_needs_a_title() -> None:
	with pytest.raises(ValueError, match="An alert needs a `title`"):
		insert_a_daysteward_reminder_py_module.insert_reminder({"fires_at": "2026-11-10T17:00"})


def test_a_malformed_alert_never_reaches_the_database_table() -> None:
	_event()
	with pytest.raises(ValueError, match="`opens` takes one link"):
		insert_a_daysteward_reminder_py_module.insert_reminder({"event_key": "k1", "minutes_before": 10, "opens": "Notes/Ada.mdai"})
	assert _rows() == []


@pytest.mark.parametrize("reminder", [["k1", 10], "k1", None])
def test_a_reminder_comes_as_an_object(reminder) -> None:
	with pytest.raises(ValueError, match="A reminder comes as an object"):
		insert_a_daysteward_reminder_py_module.insert_reminder(reminder)


def test_a_key_a_reminder_does_not_hold_is_refused() -> None:
	with pytest.raises(ValueError, match="not `fired_at`, `key`"):
		insert_a_daysteward_reminder_py_module.insert_reminder({"fires_at": "2026-11-10T17:00", "title": "Call", "key": "k1", "fired_at": None})


def test_the_py_script_prints_the_reminder_as_stored(capsys) -> None:
	_event()
	sent = json.dumps({"event_key": "k1", "minutes_before": 10})
	assert insert_a_daysteward_reminder_py_script.main(["--reminder", sent]) == 0
	printed = json.loads(capsys.readouterr().out)
	assert printed == {"reminder": _rows()[0]}
	assert printed["reminder"]["fires_at"] == "2026-11-10T14:50:00"


def test_the_py_script_exits_1_and_says_why_on_a_reminder_it_refuses(capsys) -> None:
	sent = json.dumps({"event_key": "k9", "minutes_before": 10})
	assert insert_a_daysteward_reminder_py_script.main(["--reminder", sent]) == 1
	assert "No event holds the key 'k9'" in json.loads(capsys.readouterr().out)["error"]
	assert _rows() == []

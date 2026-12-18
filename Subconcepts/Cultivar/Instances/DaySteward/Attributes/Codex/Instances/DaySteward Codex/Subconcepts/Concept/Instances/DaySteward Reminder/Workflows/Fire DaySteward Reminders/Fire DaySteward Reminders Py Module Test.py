import json
from datetime import datetime
from functools import cache

import pytest

import daysteward_alert_py_module
import daysteward_event_py_module
import daysteward_reminder_py_module
import fire_daysteward_reminders_py_module
import fire_daysteward_reminders_py_script
import insert_a_daysteward_event_py_module
import insert_a_daysteward_reminder_py_module
import localdb_connection_py_module
import localdb_delete_py_module
import localdb_get_list_py_module
import localdb_get_record_py_module
import localdb_migrate_py_module
import localdb_update_py_module
import update_a_daysteward_event_py_module

MORNING = datetime(2026, 11, 10, 9, 0, 0)
# Two seconds into the minute a reminder ten minutes before a 15:00 event is due.
ON_TIME = datetime(2026, 11, 10, 14, 50, 2)


@cache
def _schemas() -> dict[str, dict]:
	held = localdb_connection_py_module.collect_database_table_metadata()
	return {
		database_table: held[database_table]
		for database_table in (daysteward_event_py_module.DATABASE_TABLE, daysteward_reminder_py_module.DATABASE_TABLE)
	}


@pytest.fixture(autouse=True)
def grove(tmp_path, monkeypatch) -> dict:
	schemas = _schemas()
	monkeypatch.setattr(localdb_connection_py_module, "DEFAULT_DB_PATH", tmp_path / "localdb.db")
	monkeypatch.setattr(localdb_connection_py_module, "collect_database_table_metadata", lambda: schemas)
	localdb_migrate_py_module.migrate()
	held = {"now": ON_TIME, "alerts": [], "answer": {"shown": True, "why": None}}

	def _fire_alert(alert: dict) -> dict:
		held["alerts"].append(daysteward_alert_py_module.checked_alert(alert))
		return held["answer"]

	monkeypatch.setattr(fire_daysteward_reminders_py_module, "_now", lambda: held["now"])
	monkeypatch.setattr(insert_a_daysteward_reminder_py_module, "_now", lambda: MORNING)
	monkeypatch.setattr(daysteward_alert_py_module, "fire_alert", _fire_alert)
	return held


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


def _stored(reminder: dict) -> dict:
	return localdb_get_record_py_module.get_record(
		database_table=daysteward_reminder_py_module.DATABASE_TABLE, id=reminder["id"]
	)


def _answer(key: str, *, values: dict) -> None:
	# Changed under the update, as a raw write to the `@Database Table` is.
	(event,) = localdb_get_list_py_module.get_list(
		database_table=daysteward_event_py_module.DATABASE_TABLE, filter={"key": key}
	)
	localdb_update_py_module.update(
		database_table=daysteward_event_py_module.DATABASE_TABLE, id=event["id"], row_dict=values
	)


def test_a_reminder_that_is_due_fires_as_its_alert_and_is_marked(grove) -> None:
	_event()
	reminder = _reminder(event_key="k1", minutes_before=10)
	fired = fire_daysteward_reminders_py_module.fire_reminders()
	assert grove["alerts"] == [
		{"title": "Standup", "body": "Starts at 15:00.", "opens": None, "buttons": []}
	]
	assert fired == {
		"due": 1,
		"shown": 1,
		"reminders": [
			{
				"id": reminder["id"],
				"title": "Standup",
				"fires_at": "2026-11-10T14:50:00",
				"event_key": "k1",
				"shown": True,
				"why": None,
			}
		],
	}
	assert _stored(reminder)["fired_at"] == "2026-11-10T14:50:02"


def test_an_events_reminder_shows_the_event_as_it_is_when_it_fires(grove) -> None:
	_event(location="Room 4")
	_reminder(event_key="k1", minutes_before=10)
	update_a_daysteward_event_py_module.update_event("k1", changes={"title": "Daily standup", "location": "Room 5,\n  second floor"})
	fired = fire_daysteward_reminders_py_module.fire_reminders()
	assert grove["alerts"] == [
		{"title": "Daily standup", "body": "Starts at 15:00. Where: Room 5, second floor", "opens": None, "buttons": []}
	]
	assert fired["reminders"][0]["title"] == "Daily standup"


def test_words_given_to_an_events_reminder_show_in_place_of_the_events(grove) -> None:
	_event()
	_reminder(event_key="k1", minutes_before=10, title="Call with Ada")
	_reminder(event_key="k1", fires_at="2026-11-10T14:50:01", body="Bring the draft.")
	update_a_daysteward_event_py_module.update_event("k1", changes={"title": "Daily standup"})
	fire_daysteward_reminders_py_module.fire_reminders()
	assert [(alert["title"], alert["body"]) for alert in grove["alerts"]] == [
		("Call with Ada", "Starts at 15:00."),
		("Daily standup", "Bring the draft."),
	]


def test_an_events_reminder_on_an_earlier_day_says_the_day_it_starts(grove) -> None:
	_event()
	_reminder(event_key="k1", minutes_before=24 * 60)
	grove["now"] = datetime(2026, 11, 9, 15, 0, 2)
	fire_daysteward_reminders_py_module.fire_reminders()
	assert grove["alerts"][0]["body"] == "Starts Tuesday, November 10, at 15:00."


def test_an_all_day_events_reminder_says_its_day_beside_the_moment_it_shows(grove) -> None:
	_event(starts_at="2026-11-12", ends_at=None, all_day=True)
	_reminder(event_key="k1", minutes_before=7 * 60)
	_reminder(event_key="k1", minutes_before=6 * 60)
	grove["now"] = datetime(2026, 11, 11, 17, 0, 2)
	fire_daysteward_reminders_py_module.fire_reminders()
	grove["now"] = datetime(2026, 11, 12, 8, 0, 0)
	fire_daysteward_reminders_py_module.fire_reminders()
	assert [alert["body"] for alert in grove["alerts"]] == [
		"All day Thursday, November 12.",
		"All day today. Was due Wednesday, November 11, at 18:00.",
	]


def test_the_alert_that_fires_is_the_whole_alert_the_reminder_holds(grove) -> None:
	alert = {
		"title": "Call the dentist",
		"body": "Ask about Thursday.",
		"opens": {"chat": "`@Walk a DaySteward Brief Skill`"},
		"buttons": [{"label": "Review", "opens": {"chat": "`@Walk a DaySteward Brief Skill`"}}],
	}
	_reminder(fires_at="2026-11-10T14:50:00", **alert)
	fire_daysteward_reminders_py_module.fire_reminders()
	assert grove["alerts"] == [alert]


def test_a_reminder_not_yet_due_waits(grove) -> None:
	_event()
	reminder = _reminder(event_key="k1", minutes_before=5)
	assert fire_daysteward_reminders_py_module.fire_reminders() == {"due": 0, "shown": 0, "reminders": []}
	assert grove["alerts"] == []
	assert _stored(reminder)["fired_at"] is None


def test_a_reminder_fires_once(grove) -> None:
	_reminder(fires_at="2026-11-10T14:50:00", title="Call the dentist")
	fire_daysteward_reminders_py_module.fire_reminders()
	grove["now"] = datetime(2026, 11, 10, 14, 51, 2)
	assert fire_daysteward_reminders_py_module.fire_reminders()["due"] == 0
	assert len(grove["alerts"]) == 1


def test_reminders_fire_earliest_first(grove) -> None:
	_reminder(fires_at="2026-11-10T14:50:00", title="Second")
	_reminder(fires_at="2026-11-10T14:49:30", title="First")
	_reminder(fires_at="2026-11-10T14:50:02", title="Third")
	fire_daysteward_reminders_py_module.fire_reminders()
	assert [alert["title"] for alert in grove["alerts"]] == ["First", "Second", "Third"]


def test_a_late_reminder_says_when_it_was_due(grove) -> None:
	_event()
	_reminder(event_key="k1", minutes_before=10)
	_reminder(fires_at="2026-11-10T14:45:00", title="Call the dentist")
	grove["now"] = datetime(2026, 11, 10, 14, 58, 2)
	fire_daysteward_reminders_py_module.fire_reminders()
	assert [(alert["title"], alert["body"]) for alert in grove["alerts"]] == [
		("Call the dentist", "Was due at 14:45."),
		("Standup", "Starts at 15:00. Was due at 14:50."),
	]


def test_a_reminder_due_on_an_earlier_day_says_the_day(grove) -> None:
	_reminder(fires_at="2026-11-09T17:00:00", title="Call the dentist", body="Ask about Thursday.")
	fire_daysteward_reminders_py_module.fire_reminders()
	assert grove["alerts"][0]["body"] == "Ask about Thursday. Was due Monday, November 9, at 17:00."


def test_a_reminder_fired_within_the_minute_says_nothing_of_when_it_was_due(grove) -> None:
	_reminder(fires_at="2026-11-10T14:49:02", title="Call the dentist")
	fire_daysteward_reminders_py_module.fire_reminders()
	assert grove["alerts"][0]["body"] is None


def test_a_late_reminder_whose_event_has_ended_is_marked_with_no_alert(grove) -> None:
	_event()
	reminder = _reminder(event_key="k1", minutes_before=10)
	grove["now"] = datetime(2026, 11, 10, 15, 30, 0)
	fired = fire_daysteward_reminders_py_module.fire_reminders()
	assert grove["alerts"] == []
	assert (fired["due"], fired["shown"]) == (1, 0)
	assert fired["reminders"][0]["why"] == "It came due while no tick ran, and its event has ended."
	assert _stored(reminder)["fired_at"] == "2026-11-10T15:30:00"


def test_a_late_reminder_whose_event_still_runs_fires(grove) -> None:
	_event()
	_reminder(event_key="k1", minutes_before=10)
	grove["now"] = datetime(2026, 11, 10, 15, 29, 59)
	assert fire_daysteward_reminders_py_module.fire_reminders()["shown"] == 1


def test_a_reminder_at_the_start_of_an_event_with_no_end_fires_on_time(grove) -> None:
	_event(ends_at=None)
	_reminder(event_key="k1", minutes_before=0)
	grove["now"] = datetime(2026, 11, 10, 15, 0, 2)
	assert fire_daysteward_reminders_py_module.fire_reminders()["shown"] == 1
	assert grove["alerts"][0]["body"] == "Starts at 15:00."


def test_a_reminder_with_no_event_always_fires(grove) -> None:
	_reminder(fires_at="2026-11-03T08:00:00", title="Call the dentist")
	assert fire_daysteward_reminders_py_module.fire_reminders()["shown"] == 1
	assert grove["alerts"][0]["body"] == "Was due Tuesday, November 3, at 08:00."


@pytest.mark.parametrize("answer", [None, False])
def test_a_reminder_whose_event_is_no_longer_attending_is_marked_with_no_alert(grove, answer) -> None:
	_event()
	reminder = _reminder(event_key="k1", minutes_before=10)
	_answer("k1", values={"attending": answer})
	fired = fire_daysteward_reminders_py_module.fire_reminders()
	assert grove["alerts"] == []
	assert fired["reminders"][0]["why"] == "Its event is no longer Attending."
	assert _stored(reminder)["fired_at"] == "2026-11-10T14:50:02"


def test_a_reminder_whose_event_is_gone_is_marked_with_no_alert(grove) -> None:
	event = _event()
	reminder = _reminder(event_key="k1", minutes_before=10)
	localdb_delete_py_module.delete(database_table=daysteward_event_py_module.DATABASE_TABLE, id=event["id"])
	fired = fire_daysteward_reminders_py_module.fire_reminders()
	assert grove["alerts"] == []
	assert fired["reminders"][0]["why"] == "Its event is no longer on the calendar."
	assert _stored(reminder)["fired_at"] is not None


def test_where_no_alert_shows_a_reminder_is_still_marked(grove) -> None:
	grove["answer"] = {"shown": False, "why": "`@Ubuntu OS` has no way to show a notification."}
	reminder = _reminder(fires_at="2026-11-10T14:50:00", title="Call the dentist")
	fired = fire_daysteward_reminders_py_module.fire_reminders()
	assert len(grove["alerts"]) == 1
	assert (fired["due"], fired["shown"]) == (1, 0)
	assert fired["reminders"][0]["why"] == "`@Ubuntu OS` has no way to show a notification."
	assert _stored(reminder)["fired_at"] == "2026-11-10T14:50:02"
	assert fire_daysteward_reminders_py_module.fire_reminders()["due"] == 0


@pytest.mark.parametrize(
	"broken, why",
	[
		({"opens": "{not json"}, "`opens` holds text that is not JSON"),
		({"buttons": json.dumps([{"label": "Review"}])}, "Each button holds"),
		({"title": "  "}, "`title` takes text"),
	],
)
def test_a_reminder_whose_alert_cannot_be_read_is_marked_and_the_rest_still_fire(
	grove, monkeypatch, broken, why
) -> None:
	shown: list[dict] = []

	def _fire_alert(alert: dict) -> dict:
		shown.append(daysteward_alert_py_module.checked_alert(alert))
		return {"shown": True, "why": None}

	monkeypatch.setattr(daysteward_alert_py_module, "fire_alert", _fire_alert)
	bad = _reminder(fires_at="2026-11-10T14:49:30", title="Pick up the parcel")
	localdb_update_py_module.update(
		database_table=daysteward_reminder_py_module.DATABASE_TABLE, id=bad["id"], row_dict=broken
	)
	_reminder(fires_at="2026-11-10T14:50:00", title="Call the dentist")
	fired = fire_daysteward_reminders_py_module.fire_reminders()
	assert [alert["title"] for alert in shown] == ["Call the dentist"]
	assert (fired["due"], fired["shown"]) == (2, 1)
	assert fired["reminders"][0]["shown"] is False
	assert fired["reminders"][0]["why"].startswith("Its alert could not be read: ")
	assert why in fired["reminders"][0]["why"]
	assert _stored(bad)["fired_at"] == "2026-11-10T14:50:02"


def test_a_reminder_removed_as_the_tick_reaches_it_shows_nothing(grove, monkeypatch) -> None:
	reminder = _reminder(fires_at="2026-11-10T14:50:00", title="Call the dentist")
	listed = localdb_get_list_py_module.get_list

	def _list_then_remove(**arguments) -> list[dict]:
		rows = listed(**arguments)
		if arguments["database_table"] == daysteward_reminder_py_module.DATABASE_TABLE:
			localdb_delete_py_module.delete(database_table=daysteward_reminder_py_module.DATABASE_TABLE, id=reminder["id"])
		return rows

	monkeypatch.setattr(localdb_get_list_py_module, "get_list", _list_then_remove)
	fired = fire_daysteward_reminders_py_module.fire_reminders()
	assert grove["alerts"] == []
	assert fired["reminders"][0]["why"] == "It was fired or removed as this tick reached it."


def test_the_py_script_prints_what_fired(grove, capsys) -> None:
	_reminder(fires_at="2026-11-10T14:50:00", title="Call the dentist")
	assert fire_daysteward_reminders_py_script.main([]) == 0
	printed = json.loads(capsys.readouterr().out)
	assert (printed["due"], printed["shown"]) == (1, 1)
	assert printed["reminders"][0]["title"] == "Call the dentist"
	assert len(grove["alerts"]) == 1


def test_the_py_script_with_nothing_due_fires_nothing(grove, capsys) -> None:
	assert fire_daysteward_reminders_py_script.main([]) == 0
	assert json.loads(capsys.readouterr().out) == {"due": 0, "shown": 0, "reminders": []}
	assert grove["alerts"] == []


def test_the_py_script_exits_1_where_the_database_table_is_missing(
	grove, monkeypatch, tmp_path, capsys
) -> None:
	monkeypatch.setattr(localdb_connection_py_module, "DEFAULT_DB_PATH", tmp_path / "empty.db")
	monkeypatch.setattr(localdb_connection_py_module, "collect_database_table_metadata", lambda: {})
	localdb_migrate_py_module.migrate()
	assert fire_daysteward_reminders_py_script.main([]) == 1
	assert "error" in json.loads(capsys.readouterr().out)
	assert grove["alerts"] == []

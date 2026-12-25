import json
from datetime import datetime
from functools import cache

import pytest

import daysteward_event_py_module
import daysteward_reminder_py_module
import insert_a_daysteward_event_py_module
import grovedb_connection_py_module
import grovedb_get_list_py_module
import grovedb_insert_py_module
import grovedb_migrate_py_module
import update_a_daysteward_event_py_module
import update_a_daysteward_event_py_script

BEFORE = datetime(2026, 11, 10, 9, 0, 0)
AFTER = datetime(2026, 11, 10, 18, 0, 0)


@cache
def _schemas() -> dict[str, dict]:
	held = grovedb_connection_py_module.collect_database_table_metadata()
	return {
		database_table: held[database_table]
		for database_table in (daysteward_event_py_module.DATABASE_TABLE, daysteward_reminder_py_module.DATABASE_TABLE)
	}


@pytest.fixture(autouse=True)
def db(tmp_path, monkeypatch):
	schemas = _schemas()
	monkeypatch.setattr(grovedb_connection_py_module, "DEFAULT_DB_PATH", tmp_path / "localdb.db")
	monkeypatch.setattr(grovedb_connection_py_module, "collect_database_table_metadata", lambda: schemas)
	monkeypatch.setattr(update_a_daysteward_event_py_module, "_now", lambda: BEFORE)
	grovedb_migrate_py_module.migrate()


def _insert(key: str = "k1", **values) -> dict:
	return insert_a_daysteward_event_py_module.insert_event(
		{
			"key": key,
			"title": "Standup",
			"starts_at": "2026-11-10T15:00:00",
			"ends_at": "2026-11-10T15:30:00",
			**values,
		}
	)


def _stored(key: str = "k1") -> dict:
	(row,) = grovedb_get_list_py_module.get_list(
		database_table=daysteward_event_py_module.DATABASE_TABLE, filter={"key": key}
	)
	return row


def test_an_answer_is_recorded() -> None:
	_insert()
	assert update_a_daysteward_event_py_module.update_event("k1", changes={"attending": True})["attending"] == 1
	assert update_a_daysteward_event_py_module.update_event("k1", changes={"attending": False})["attending"] == 0
	assert update_a_daysteward_event_py_module.update_event("k1", changes={"attending": None})["attending"] is None
	assert _stored()["attending"] is None


@pytest.mark.parametrize("answer", [True, False])
@pytest.mark.parametrize(
	"move",
	[{"starts_at": "2026-11-10T14:00:00"}, {"ends_at": "2026-11-10T16:00:00"}, {"cancelled": True}],
)
def test_a_new_time_or_a_cancellation_asks_the_user_again(answer, move) -> None:
	_insert(attending=answer)
	event = update_a_daysteward_event_py_module.update_event("k1", changes=move)
	assert event["attending"] is None
	assert event == _stored()


def test_an_event_written_again_unchanged_keeps_the_answer() -> None:
	stored = _insert(attending=True, location="Room 4")
	again = {"title": "Standup", "starts_at": "2026-11-10T15:00", "ends_at": "2026-11-10 15:30:00", "cancelled": False}
	assert update_a_daysteward_event_py_module.update_event("k1", changes=again) == stored


def test_a_change_to_anything_but_the_time_keeps_the_answer() -> None:
	_insert(attending=True)
	event = update_a_daysteward_event_py_module.update_event("k1", changes={"title": "Daily Standup", "location": "Room 4", "trouble": None})
	assert (event["title"], event["location"], event["attending"]) == ("Daily Standup", "Room 4", 1)


def test_an_answer_given_with_a_new_time_stands() -> None:
	_insert(attending=False)
	event = update_a_daysteward_event_py_module.update_event("k1", changes={"starts_at": "2026-11-10T14:00:00", "attending": True})
	assert (event["starts_at"], event["attending"]) == ("2026-11-10T14:00:00", 1)


@pytest.mark.parametrize("answer", [True, False])
def test_an_answer_settles_what_was_unclear(answer) -> None:
	_insert(trouble="The room was unclear.")
	event = update_a_daysteward_event_py_module.update_event("k1", changes={"attending": answer})
	assert (event["attending"], event["trouble"]) == (int(answer), None)


def test_an_answer_given_with_trouble_keeps_the_trouble_it_gives() -> None:
	_insert(trouble="The room was unclear.")
	event = update_a_daysteward_event_py_module.update_event("k1", changes={"attending": True, "trouble": "The time is unclear."})
	assert (event["attending"], event["trouble"]) == (1, "The time is unclear.")


@pytest.mark.parametrize(
	"changes",
	[
		{"title": "Daily standup", "location": "Room 4"},
		{"starts_at": "2026-11-10T14:00:00"},
		{"attending": None},
	],
)
def test_a_change_with_no_answer_keeps_what_was_unclear(changes) -> None:
	_insert(attending=True, trouble="The room was unclear.")
	assert update_a_daysteward_event_py_module.update_event("k1", changes=changes)["trouble"] == "The room was unclear."


def test_one_answer_for_a_batch_settles_each_of_its_events() -> None:
	_insert("mon", starts_at="2026-11-16T09:00:00", ends_at=None, batch="standups", trouble="The room was unclear.")
	_insert("tue", starts_at="2026-11-17T09:00:00", ends_at=None, batch="standups", trouble="The room was unclear.")
	events = update_a_daysteward_event_py_module.update_batch("standups", changes={"attending": False})
	assert [(event["attending"], event["trouble"]) for event in events] == [(0, None), (0, None)]


def test_a_cancelled_event_leaves_its_batch() -> None:
	_insert(attending=True, batch="standups")
	event = update_a_daysteward_event_py_module.update_event("k1", changes={"cancelled": True})
	assert (event["cancelled"], event["attending"], event["batch"]) == (1, None, None)


def test_a_cancelled_event_is_never_answered_as_attending() -> None:
	_insert(cancelled=True)
	with pytest.raises(ValueError, match="never Attending"):
		update_a_daysteward_event_py_module.update_event("k1", changes={"attending": True})
	_insert("k2", attending=True)
	with pytest.raises(ValueError, match="never Attending"):
		update_a_daysteward_event_py_module.update_event("k2", changes={"cancelled": True, "attending": True})
	assert (_stored()["attending"], _stored("k2")["cancelled"]) == (None, 0)
	assert update_a_daysteward_event_py_module.update_event("k1", changes={"attending": False})["attending"] == 0


def test_an_event_that_has_ended_is_not_cancelled(monkeypatch) -> None:
	stored = _insert(attending=True)
	monkeypatch.setattr(update_a_daysteward_event_py_module, "_now", lambda: AFTER)
	assert update_a_daysteward_event_py_module.update_event("k1", changes={"cancelled": True}) == stored
	event = update_a_daysteward_event_py_module.update_event("k1", changes={"cancelled": True, "trouble": "Gone from the feed."})
	assert (event["cancelled"], event["attending"], event["trouble"]) == (0, 1, "Gone from the feed.")


def test_an_event_coming_back_from_a_cancellation_asks_the_user_again() -> None:
	_insert(cancelled=True, attending=False)
	event = update_a_daysteward_event_py_module.update_event("k1", changes={"cancelled": False})
	assert (event["cancelled"], event["attending"]) == (0, None)


def test_a_moved_start_past_the_end_is_refused_and_nothing_is_written() -> None:
	stored = _insert(attending=True)
	with pytest.raises(ValueError, match="before it starts"):
		update_a_daysteward_event_py_module.update_event("k1", changes={"starts_at": "2026-11-10T16:00:00"})
	assert _stored() == stored


def test_an_event_keeps_its_key() -> None:
	_insert()
	with pytest.raises(ValueError, match="keeps its key"):
		update_a_daysteward_event_py_module.update_event("k1", changes={"key": "k2"})
	assert update_a_daysteward_event_py_module.update_event("k1", changes={"key": "k1", "title": "Sync"})["title"] == "Sync"


def test_a_key_no_event_holds_is_refused() -> None:
	with pytest.raises(ValueError, match="k9"):
		update_a_daysteward_event_py_module.update_event("k9", changes={"attending": True})


def test_empty_changes_are_refused() -> None:
	_insert()
	with pytest.raises(ValueError, match="Nothing to update"):
		update_a_daysteward_event_py_module.update_event("k1", changes={})


def test_a_column_the_database_table_lacks_is_refused() -> None:
	stored = _insert()
	with pytest.raises(ValueError, match="colour"):
		update_a_daysteward_event_py_module.update_event("k1", changes={"colour": "red", "title": "Sync"})
	assert _stored() == stored


def test_one_answer_reaches_each_unapproved_event_of_a_batch() -> None:
	_insert("mon", starts_at="2026-11-16T09:00:00", ends_at=None, batch="standups")
	_insert("tue", starts_at="2026-11-17T09:00:00", ends_at=None, batch="standups")
	_insert("wed", starts_at="2026-11-18T09:00:00", ends_at=None, batch="standups", attending=False)
	_insert("fair", starts_at="2026-11-16T09:00:00", ends_at=None, batch="fairs")
	_insert("solo", starts_at="2026-11-16T09:00:00", ends_at=None)
	events = update_a_daysteward_event_py_module.update_batch("standups", changes={"attending": True})
	assert [(event["key"], event["attending"]) for event in events] == [("mon", 1), ("tue", 1)]
	assert [_stored(key)["attending"] for key in ("wed", "fair", "solo")] == [0, None, None]


def test_a_batch_with_no_unapproved_event_is_refused() -> None:
	_insert(batch="standups", attending=True)
	with pytest.raises(ValueError, match="standups"):
		update_a_daysteward_event_py_module.update_batch("standups", changes={"attending": False})
	assert _stored()["attending"] == 1


def test_the_py_script_prints_each_event_it_changed(capsys) -> None:
	_insert("mon", batch="standups")
	_insert("tue", batch="standups")
	answer = json.dumps({"attending": True})
	assert update_a_daysteward_event_py_script.main(["--key", "mon", "--changes", answer]) == 0
	assert [event["key"] for event in json.loads(capsys.readouterr().out)["events"]] == ["mon"]
	assert update_a_daysteward_event_py_script.main(["--batch", "standups", "--changes", answer]) == 0
	assert json.loads(capsys.readouterr().out)["events"] == [_stored("tue")]
	assert _stored("tue")["attending"] == 1


@pytest.mark.parametrize("target", [[], ["--key", "k1", "--batch", "standups"]])
def test_the_py_script_takes_a_key_or_a_batch_and_never_both(target, capsys) -> None:
	stored = _insert(batch="standups")
	assert update_a_daysteward_event_py_script.main([*target, "--changes", json.dumps({"attending": True})]) == 1
	assert "--batch" in json.loads(capsys.readouterr().out)["error"]
	assert _stored() == stored


def test_the_py_script_exits_1_and_says_why_on_a_change_a_rule_refuses(capsys) -> None:
	_insert(cancelled=True)
	assert update_a_daysteward_event_py_script.main(["--key", "k1", "--changes", json.dumps({"attending": True})]) == 1
	assert "never Attending" in json.loads(capsys.readouterr().out)["error"]


def _reminder(title: str, *, event_key: str | None = "k1", fired_at: str | None = None) -> None:
	grovedb_insert_py_module.insert(
		database_table=daysteward_reminder_py_module.DATABASE_TABLE,
		row_dict={
			"fires_at": "2026-11-10T14:50:00",
			"title": title,
			"event_key": event_key,
			"fired_at": fired_at,
		},
	)


def _reminders() -> list[str]:
	rows = grovedb_get_list_py_module.get_list(database_table=daysteward_reminder_py_module.DATABASE_TABLE, limit=0)
	return sorted(row["title"] for row in rows)


@pytest.mark.parametrize(
	"changes",
	[
		{"attending": False},
		{"attending": None},
		{"starts_at": "2026-11-10T14:00:00"},
		{"ends_at": "2026-11-10T16:00:00"},
		{"cancelled": True},
	],
)
def test_an_event_that_stops_being_attending_loses_each_reminder_still_to_fire(changes) -> None:
	_insert(attending=True)
	_insert("k2", attending=True)
	_reminder("Ten before")
	_reminder("An hour before")
	_reminder("Already fired", fired_at="2026-11-10T08:00:00")
	_reminder("Another event", event_key="k2")
	_reminder("No event", event_key=None)
	assert update_a_daysteward_event_py_module.update_event("k1", changes=changes)["attending"] != 1
	assert _reminders() == ["Already fired", "Another event", "No event"]


def test_an_event_moved_with_the_answer_given_loses_the_reminders_set_for_its_old_time() -> None:
	_insert(attending=True)
	_reminder("Ten before")
	moved = update_a_daysteward_event_py_module.update_event("k1", changes={"starts_at": "2026-11-10T14:00:00", "attending": True})
	assert moved["attending"] == 1
	assert _reminders() == []


@pytest.mark.parametrize(
	"changes",
	[
		{"title": "Daily standup", "location": "Room 4"},
		{"attending": True},
		{"starts_at": "2026-11-10T15:00", "cancelled": False},
		{"batch": "Standups", "trouble": "The room was unclear."},
	],
)
def test_an_event_that_stays_attending_as_it_stood_keeps_its_reminders(changes) -> None:
	_insert(attending=True)
	_reminder("Ten before")
	assert update_a_daysteward_event_py_module.update_event("k1", changes=changes)["attending"] == 1
	assert _reminders() == ["Ten before"]


def test_an_event_that_was_not_attending_has_no_reminder_removed() -> None:
	_insert(attending=None)
	_reminder("Water the plants")
	update_a_daysteward_event_py_module.update_event("k1", changes={"starts_at": "2026-11-10T14:00:00"})
	update_a_daysteward_event_py_module.update_event("k1", changes={"attending": False})
	assert _reminders() == ["Water the plants"]


def test_a_change_that_is_refused_removes_no_reminder() -> None:
	_insert(attending=True)
	_reminder("Ten before")
	with pytest.raises(ValueError, match="before it starts"):
		update_a_daysteward_event_py_module.update_event("k1", changes={"ends_at": "2026-11-10T14:00:00"})
	assert _reminders() == ["Ten before"]

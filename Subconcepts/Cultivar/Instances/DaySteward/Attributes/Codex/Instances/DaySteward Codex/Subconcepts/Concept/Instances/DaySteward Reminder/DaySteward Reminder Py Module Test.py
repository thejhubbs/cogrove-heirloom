from datetime import datetime
from functools import cache

import pytest

import daysteward_reminder_py_module
import localdb_connection_py_module
import localdb_get_list_py_module
import localdb_insert_py_module
import localdb_migrate_py_module

NOW = datetime(2026, 11, 10, 9, 0, 0)

_ALERT = {
	"title": "Standup",
	"body": "Starts at 15:00.",
	"opens": {"chat": "`@Walk a DaySteward Brief Skill`"},
	"buttons": [{"label": "Review", "opens": {"chat": "`@Walk a DaySteward Brief Skill`"}}],
}


@cache
def _schema() -> dict[str, dict]:
	return localdb_connection_py_module.collect_database_table_metadata()[daysteward_reminder_py_module.DATABASE_TABLE]


@pytest.fixture(autouse=True)
def db(tmp_path, monkeypatch):
	schema = _schema()
	monkeypatch.setattr(localdb_connection_py_module, "DEFAULT_DB_PATH", tmp_path / "localdb.db")
	monkeypatch.setattr(
		localdb_connection_py_module, "collect_database_table_metadata", lambda: {daysteward_reminder_py_module.DATABASE_TABLE: schema}
	)
	localdb_migrate_py_module.migrate()


def _reminder(title: str, *, event_key: str | None = None, fired_at: str | None = None) -> int:
	return localdb_insert_py_module.insert(
		database_table=daysteward_reminder_py_module.DATABASE_TABLE,
		row_dict={
			"fires_at": "2026-11-10T14:50:00",
			"title": title,
			"event_key": event_key,
			"fired_at": fired_at,
		},
	)


def _titles() -> list[str]:
	rows = localdb_get_list_py_module.get_list(database_table=daysteward_reminder_py_module.DATABASE_TABLE, limit=0)
	return sorted(row["title"] for row in rows)


def test_an_alert_is_stored_and_read_back_whole() -> None:
	columns = daysteward_reminder_py_module.alert_columns(_ALERT)
	assert columns["title"] == "Standup" and columns["body"] == "Starts at 15:00."
	assert isinstance(columns["opens"], str) and isinstance(columns["buttons"], str)
	assert daysteward_reminder_py_module.stored_alert(columns) == _ALERT


def test_an_alert_with_no_link_holds_none() -> None:
	bare = {"title": "Standup", "body": None, "opens": None, "buttons": []}
	columns = daysteward_reminder_py_module.alert_columns(bare)
	assert columns == {"title": "Standup", "body": None, "opens": None, "buttons": None}
	assert daysteward_reminder_py_module.stored_alert(columns) == {**bare, "buttons": None}


@pytest.mark.parametrize("column", ["opens", "buttons"])
def test_a_link_that_is_not_json_is_refused_by_its_column(column) -> None:
	held = {**daysteward_reminder_py_module.alert_columns(_ALERT), column: "{not json"}
	with pytest.raises(ValueError, match=f"`{column}` holds text that is not JSON"):
		daysteward_reminder_py_module.stored_alert(held)


def test_an_event_loses_each_reminder_still_to_fire() -> None:
	_reminder("Ten before", event_key="k1")
	_reminder("An hour before", event_key="k1")
	_reminder("Already fired", event_key="k1", fired_at="2026-11-10T14:50:02")
	_reminder("Another event", event_key="k2")
	_reminder("No event")
	assert daysteward_reminder_py_module.remove_unfired("k1") == 2
	assert _titles() == ["Already fired", "Another event", "No event"]
	assert daysteward_reminder_py_module.remove_unfired("k1") == 0


def test_a_time_on_the_day_it_is_said_goes_without_its_day() -> None:
	assert daysteward_reminder_py_module.said_time(datetime(2026, 11, 10, 15, 0), beside=NOW) == "at 15:00"
	assert daysteward_reminder_py_module.said_time(datetime(2026, 11, 10, 0, 5), beside=NOW) == "at 00:05"


def test_a_time_on_another_day_carries_its_weekday_and_date() -> None:
	said = daysteward_reminder_py_module.said_time(datetime(2026, 11, 13, 15, 0), beside=NOW)
	assert said == "Friday, November 13, at 15:00"
	assert daysteward_reminder_py_module.said_day(datetime(2026, 11, 3, 8, 30), beside=NOW) == "Tuesday, November 3"


def test_a_day_in_another_year_carries_its_year() -> None:
	assert daysteward_reminder_py_module.said_day(datetime(2027, 1, 4, 9, 0), beside=NOW) == "Monday, January 4, 2027"
	said = daysteward_reminder_py_module.said_time(datetime(2027, 1, 4, 9, 0), beside=NOW)
	assert said == "Monday, January 4, 2027, at 09:00"

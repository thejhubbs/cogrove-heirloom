import json
from functools import cache

import pytest

import daysteward_event_py_module
import insert_a_daysteward_event_py_module
import insert_a_daysteward_event_py_script
import grovedb_connection_py_module
import grovedb_get_list_py_module
import grovedb_migrate_py_module


@cache
def _event_schema() -> dict[str, dict]:
	return grovedb_connection_py_module.collect_database_table_metadata()[daysteward_event_py_module.DATABASE_TABLE]


@pytest.fixture(autouse=True)
def db(tmp_path, monkeypatch):
	schema = _event_schema()
	monkeypatch.setattr(grovedb_connection_py_module, "DEFAULT_DB_PATH", tmp_path / "localdb.db")
	monkeypatch.setattr(
		grovedb_connection_py_module, "collect_database_table_metadata", lambda: {daysteward_event_py_module.DATABASE_TABLE: schema}
	)
	grovedb_migrate_py_module.migrate()


def _rows() -> list[dict]:
	return grovedb_get_list_py_module.get_list(database_table=daysteward_event_py_module.DATABASE_TABLE, limit=0)


def test_an_event_lands_unapproved_with_a_key_of_its_own() -> None:
	first = insert_a_daysteward_event_py_module.insert_event({"title": "Standup", "starts_at": "2026-11-10T15:00"})
	second = insert_a_daysteward_event_py_module.insert_event({"title": "Standup", "starts_at": "2026-11-10T15:00"})
	assert first["attending"] is None
	assert (first["cancelled"], first["all_day"]) == (0, 0)
	assert first["starts_at"] == "2026-11-10T15:00:00"
	assert first["key"] and first["key"] != second["key"]
	assert _rows() == [first, second]


def test_an_event_keeps_the_key_and_the_answer_it_is_given() -> None:
	event = insert_a_daysteward_event_py_module.insert_event(
		{"key": "feed:abc", "title": "Dentist", "starts_at": "2026-11-10T15:00:00", "attending": True}
	)
	assert (event["key"], event["attending"]) == ("feed:abc", 1)


def test_a_key_another_event_holds_is_refused() -> None:
	event = {"key": "feed:abc", "title": "Dentist", "starts_at": "2026-11-10T15:00:00"}
	insert_a_daysteward_event_py_module.insert_event(event)
	with pytest.raises(ValueError, match="already holds the key 'feed:abc'"):
		insert_a_daysteward_event_py_module.insert_event(event)
	assert len(_rows()) == 1


def test_an_event_a_rule_refuses_never_reaches_the_database_table() -> None:
	with pytest.raises(ValueError, match="starts_at"):
		insert_a_daysteward_event_py_module.insert_event({"title": "Dentist", "starts_at": "Tuesday at three"})
	with pytest.raises(ValueError, match="title"):
		insert_a_daysteward_event_py_module.insert_event({"starts_at": "2026-11-10T15:00:00"})
	assert _rows() == []


def test_a_column_the_database_table_lacks_is_refused() -> None:
	with pytest.raises(ValueError, match="colour"):
		insert_a_daysteward_event_py_module.insert_event({"title": "Dentist", "starts_at": "2026-11-10T15:00:00", "colour": "red"})
	assert _rows() == []


def test_the_py_script_prints_the_event_as_stored(capsys) -> None:
	event = json.dumps({"title": "Fair", "starts_at": "2026-11-10", "all_day": True})
	assert insert_a_daysteward_event_py_script.main(["--event", event]) == 0
	printed = json.loads(capsys.readouterr().out)["event"]
	assert printed["ends_at"] == "2026-11-11T00:00:00"
	assert _rows() == [printed]


def test_the_py_script_exits_1_and_says_why_on_an_event_a_rule_refuses(capsys) -> None:
	event = json.dumps({"title": "Fair", "starts_at": "2026-11-10T09:00:00", "all_day": True})
	assert insert_a_daysteward_event_py_script.main(["--event", event]) == 1
	assert "all-day" in json.loads(capsys.readouterr().out)["error"]
	assert _rows() == []

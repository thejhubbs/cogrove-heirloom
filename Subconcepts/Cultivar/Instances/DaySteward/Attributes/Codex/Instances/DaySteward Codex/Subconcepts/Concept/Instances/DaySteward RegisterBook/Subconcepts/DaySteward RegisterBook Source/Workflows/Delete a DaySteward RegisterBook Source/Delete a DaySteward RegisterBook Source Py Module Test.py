import json
from functools import cache

import pytest

import py_bootstrap

import artifact_history_py_module
import version_control_py_module
import version_control_repository_py_module
import daysteward_event_py_module
import daysteward_registerbook_source_py_module
import daysteward_reminder_py_module
import delete_a_daysteward_registerbook_source_py_module
import delete_a_daysteward_registerbook_source_py_script
import insert_a_daysteward_event_py_module
import grovedb_connection_py_module
import grovedb_get_list_py_module
import grovedb_insert_py_module
import grovedb_migrate_py_module


_FOLDER = f"{py_bootstrap.CULTIVAR_INSTANCES}/DaySteward/Artifacts/Team Calendar"
_RECORD = f"{_FOLDER}/Team Calendar.mdai"


@cache
def _schemas() -> dict[str, dict]:
	every = grovedb_connection_py_module.collect_database_table_metadata()
	return {
		database_table: every[database_table]
		for database_table in (daysteward_event_py_module.DATABASE_TABLE, daysteward_reminder_py_module.DATABASE_TABLE)
	}


@pytest.fixture(autouse=True)
def grove(tmp_path, monkeypatch):
	schemas = _schemas()
	monkeypatch.setattr(grovedb_connection_py_module, "DEFAULT_DB_PATH", tmp_path / "grovedb.db")
	monkeypatch.setattr(grovedb_connection_py_module, "collect_database_table_metadata", lambda: schemas)
	grovedb_migrate_py_module.migrate()
	version_control_repository_py_module.start_repository("dev", root=tmp_path)
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", tmp_path)
	folder = tmp_path / _FOLDER
	folder.mkdir(parents=True)
	(folder / "Team Calendar.mdai").write_text("# Team Calendar\n", encoding="utf-8")
	artifact_history_py_module.commit_paths([_RECORD], message="Set up a source")
	record = {
		"name": "Team Calendar",
		"kind": "DaySteward Feed Source",
		"path": _RECORD,
	}
	monkeypatch.setattr(delete_a_daysteward_registerbook_source_py_module, "_root", lambda: tmp_path)
	monkeypatch.setattr(daysteward_registerbook_source_py_module, "record", lambda source: record)
	return tmp_path


def _event(key: str, *, source: str | None) -> dict:
	return insert_a_daysteward_event_py_module.insert_event(
		{"key": key, "source": source, "title": key, "starts_at": "2026-11-10T15:00:00", "attending": True}
	)


def _reminder(event_key: str | None, *, fired_at: str | None = None) -> None:
	grovedb_insert_py_module.insert(
		database_table=daysteward_reminder_py_module.DATABASE_TABLE,
		row_dict={
			"fires_at": "2026-11-10T14:50:00",
			"title": "Soon",
			"event_key": event_key,
			"fired_at": fired_at,
		},
	)


def _rows(database_table: str) -> list[dict]:
	return grovedb_get_list_py_module.get_list(database_table=database_table, limit=0)


def test_a_dropped_source_takes_its_events_and_its_record(grove) -> None:
	_event("standup", source="Team Calendar")
	_event("review", source="Team Calendar")
	assert delete_a_daysteward_registerbook_source_py_module.delete_source("Team Calendar") == {
		"source": "Team Calendar",
		"events": 2,
		"reminders": 0,
		"record": _RECORD,
	}
	assert _rows(daysteward_event_py_module.DATABASE_TABLE) == []
	assert not (grove / _FOLDER).exists()
	assert (grove / _FOLDER).parent.is_dir()
	assert _RECORD not in artifact_history_py_module.snapshot().paths()


def test_an_event_of_another_source_or_of_the_user_stays(grove) -> None:
	_event("standup", source="Team Calendar")
	_event("swim", source="Town Pool")
	_event("dentist", source=None)
	assert delete_a_daysteward_registerbook_source_py_module.delete_source("Team Calendar")["events"] == 1
	assert sorted(row["key"] for row in _rows(daysteward_event_py_module.DATABASE_TABLE)) == ["dentist", "swim"]


def test_each_reminder_still_to_fire_for_a_dropped_event_goes_with_it(grove) -> None:
	_event("standup", source="Team Calendar")
	_event("dentist", source=None)
	_reminder("standup")
	_reminder("standup", fired_at="2026-11-09T14:50:00")
	_reminder("dentist")
	_reminder(None)
	assert delete_a_daysteward_registerbook_source_py_module.delete_source("Team Calendar")["reminders"] == 1
	left = [(row["event_key"], row["fired_at"]) for row in _rows(daysteward_reminder_py_module.DATABASE_TABLE)]
	assert sorted(left, key=str) == sorted(
		[("standup", "2026-11-09T14:50:00"), ("dentist", None), (None, None)], key=str
	)


def test_a_source_with_no_event_is_dropped_all_the_same(grove) -> None:
	assert delete_a_daysteward_registerbook_source_py_module.delete_source("Team Calendar")["events"] == 0
	assert not (grove / _FOLDER).exists()


def test_a_record_outside_a_folder_of_its_own_is_left_with_its_events(grove, monkeypatch) -> None:
	(grove / "Team Calendar.mdai").write_text("# Team Calendar\n", encoding="utf-8")
	stray = {"name": "Team Calendar", "kind": "DaySteward Feed Source", "path": "Team Calendar.mdai"}
	monkeypatch.setattr(daysteward_registerbook_source_py_module, "record", lambda source: stray)
	_event("standup", source="Team Calendar")
	with pytest.raises(ValueError, match="not in a `@Concept - Folder` under `Artifacts/`"):
		delete_a_daysteward_registerbook_source_py_module.delete_source("Team Calendar")
	assert len(_rows(daysteward_event_py_module.DATABASE_TABLE)) == 1
	assert (grove / "Team Calendar.mdai").exists()


def test_the_py_script_prints_what_was_removed(grove, capsys) -> None:
	_event("standup", source="Team Calendar")
	assert delete_a_daysteward_registerbook_source_py_script.main(["--source", "Team Calendar"]) == 0
	assert json.loads(capsys.readouterr().out)["events"] == 1


def test_the_py_script_exits_1_for_a_name_no_record_holds(grove, monkeypatch, capsys) -> None:
	def _record(source: str) -> dict:
		raise ValueError(f"No source is named {source!r}.")

	monkeypatch.setattr(daysteward_registerbook_source_py_module, "record", _record)
	assert delete_a_daysteward_registerbook_source_py_script.main(["--source", "Gym"]) == 1
	assert "No source is named 'Gym'" in json.loads(capsys.readouterr().out)["error"]


@pytest.mark.parametrize("draft", ["edited", "new", "removed"])
def test_deleting_a_source_checks_the_whole_folder_before_removing_events(grove, draft) -> None:
	_event("standup", source="Team Calendar")
	_reminder("standup")
	path = grove / _RECORD
	if draft == "new":
		path = path.with_name("unfinished.txt")
	if draft == "removed":
		path.unlink()
	else:
		path.write_text("Draft.", encoding="utf-8")
	with pytest.raises(RuntimeError, match=path.name):
		delete_a_daysteward_registerbook_source_py_module.delete_source("Team Calendar")
	assert _RECORD in artifact_history_py_module.snapshot().paths()
	assert len(_rows(daysteward_event_py_module.DATABASE_TABLE)) == 1
	assert len(_rows(daysteward_reminder_py_module.DATABASE_TABLE)) == 1
	if draft == "removed":
		assert not path.exists()
	else:
		assert path.read_text(encoding="utf-8") == "Draft."


def test_an_open_merge_leaves_the_source_events_and_reminders_in_place(grove, monkeypatch) -> None:
	_event("standup", source="Team Calendar")
	_reminder("standup")
	prior = artifact_history_py_module.snapshot()
	monkeypatch.setattr(version_control_py_module, "merge_in_progress", lambda **kwargs: True)
	with pytest.raises(RuntimeError, match="merge is open.*Team Calendar.mdai"):
		delete_a_daysteward_registerbook_source_py_module.delete_source("Team Calendar")
	assert len(_rows(daysteward_event_py_module.DATABASE_TABLE)) == 1
	assert len(_rows(daysteward_reminder_py_module.DATABASE_TABLE)) == 1
	assert artifact_history_py_module.snapshot().commit == prior.commit
	assert (grove / _RECORD).read_bytes() == prior.read_bytes(_RECORD)


def test_a_source_removal_includes_its_other_committed_files(grove) -> None:
	part = f"{_FOLDER}/attachments/part.txt"
	(grove / part).parent.mkdir()
	(grove / part).write_text("A part.", encoding="utf-8")
	artifact_history_py_module.commit_paths([part], message="Add an attachment")
	delete_a_daysteward_registerbook_source_py_module.delete_source("Team Calendar")
	assert artifact_history_py_module.snapshot().paths() == []
	assert not (grove / _FOLDER).exists()

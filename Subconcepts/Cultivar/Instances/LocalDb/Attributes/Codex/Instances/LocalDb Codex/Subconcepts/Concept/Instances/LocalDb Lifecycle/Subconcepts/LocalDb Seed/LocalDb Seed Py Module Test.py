import json
import sqlite3

import pytest

import localdb_connection_py_module
import localdb_seed_py_module
import system_probe_py_module


@pytest.fixture
def db(tmp_path, monkeypatch):
	path = tmp_path / "localdb.db"
	conn = sqlite3.connect(str(path))
	conn.execute(
		'CREATE TABLE "note" (id INTEGER PRIMARY KEY AUTOINCREMENT, '
		'"title" TEXT, "rank" INTEGER DEFAULT 7, "done" INTEGER DEFAULT 0)'
	)
	conn.commit()
	conn.close()
	monkeypatch.setattr(localdb_connection_py_module, "DEFAULT_DB_PATH", path)
	monkeypatch.setattr(
		localdb_connection_py_module,
		"collect_database_table_metadata",
		lambda: {
			"note": {
				"title": {"declared_type": "string", "default": None},
				"rank": {"declared_type": "integer", "default": 7},
				"done": {"declared_type": "bool", "default": 0},
			}
		},
	)
	return path


@pytest.fixture
def seed_file(tmp_path, monkeypatch):
	path = tmp_path / "Note LocalDb Seed Data.json"
	monkeypatch.setattr(localdb_seed_py_module, "_probe_seed_targets", lambda: [(path, "note")])

	def write(entries) -> None:
		path.write_text(json.dumps(entries), encoding="utf-8")

	return write


def _rows(db) -> list[tuple]:
	conn = sqlite3.connect(str(db))
	try:
		return conn.execute('SELECT id, "title", "rank", "done" FROM "note" ORDER BY id').fetchall()
	finally:
		conn.close()


def test_seed_handles_nulls_defaults_bools_and_ids(db, seed_file) -> None:
	seed_file([
		{"id": 5, "title": None, "done": True},
		{"title": "b", "rank": None},
		{"title": ["x"]},
		{"title": ["x"]},
	])
	result = localdb_seed_py_module.seed()
	assert result["database_tables"]["note"]["duplicates_removed"] == 1
	assert _rows(db) == [(5, None, 7, 1), (6, "b", None, 0), (7, '["x"]', 7, 0)]


def test_seed_skips_populated_database_tables(db, seed_file) -> None:
	seed_file([{"title": "a"}])
	localdb_seed_py_module.seed()
	result = localdb_seed_py_module.seed()
	assert result["database_tables"]["note"]["status"] == "skipped"
	assert len(_rows(db)) == 1


@pytest.mark.parametrize(
	("entries", "message"),
	[
		([{"title": "a"}, {"bogus": 1}], "entry 1: Unknown column"),
		([{"title": "a"}, "not an object"], "array of objects"),
		([{"rank": 1.9}], "whole number"),
		([{"id": True}], "whole number"),
		([{"done": 2}], "true or false"),
	],
)
def test_bad_seed_files_insert_nothing(db, seed_file, entries, message) -> None:
	seed_file(entries)
	with pytest.raises(ValueError, match=message):
		localdb_seed_py_module.seed()
	assert _rows(db) == []


@pytest.mark.parametrize("limit", [-1, 0])
def test_a_limit_below_one_is_refused(db, seed_file, limit) -> None:
	seed_file([{"title": "a"}])
	with pytest.raises(ValueError, match="limit"):
		localdb_seed_py_module.seed(limit=limit)


def test_discovery_covers_every_concept_kind(monkeypatch) -> None:
	calls: list[dict] = []

	def fake_probe(**kwargs) -> dict:
		calls.append(kwargs)
		return {"system_probe_records": [{"concept": "Daily Note", "path": "x.json", "concept_kind": "subconcept"}]}

	monkeypatch.setattr(system_probe_py_module, "probe_system", fake_probe)
	targets = localdb_seed_py_module._probe_seed_targets()
	assert [database_table for _, database_table in targets] == ["daily_note"]
	assert "concept_kind" not in calls[0]

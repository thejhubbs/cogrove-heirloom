import json
import sqlite3
from pathlib import Path

import pytest

import localdb_connection_py_module
import grovedb_migrate_py_module
import grovedb_seed_py_module
import version_control_py_module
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
		lambda *, system_probe_records: {
			"note": {
				"title": {"declared_type": "string", "default": None},
				"rank": {"declared_type": "integer", "default": 7},
				"done": {"declared_type": "bool", "default": 0},
			}
		},
	)
	return path


@pytest.fixture
def seed_file(monkeypatch):
	def write(entries) -> None:
		record = {
			"concept": "Note", "facet_chain": ["localdb_seed_data"],
			"path": "Note LocalDb Seed Data.json", "text": json.dumps(entries),
		}
		monkeypatch.setattr(system_probe_py_module, "scan_system_probe_records", lambda *, include_text: [record])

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
	result = grovedb_seed_py_module.seed()
	assert result["database_tables"]["note"]["duplicates_removed"] == 1
	assert _rows(db) == [(5, None, 7, 1), (6, "b", None, 0), (7, '["x"]', 7, 0)]


def test_seed_skips_populated_database_tables(db, seed_file) -> None:
	seed_file([{"title": "a"}])
	grovedb_seed_py_module.seed()
	result = grovedb_seed_py_module.seed()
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
		grovedb_seed_py_module.seed()
	assert _rows(db) == []


@pytest.mark.parametrize("limit", [-1, 0])
def test_a_limit_below_one_is_refused(db, seed_file, limit) -> None:
	seed_file([{"title": "a"}])
	with pytest.raises(ValueError, match="limit"):
		grovedb_seed_py_module.seed(limit=limit)


def test_a_new_database_takes_its_columns_and_first_rows_from_the_commit(test_grove: Path, tmp_path, monkeypatch) -> None:
	folder = next(test_grove.rglob("LocalDb Seed.mdai")).parent
	table = folder / "LocalDb Seed LocalDb Table.mdai"
	data = folder / "LocalDb Seed LocalDb Seed Data.json"
	paths = [p.relative_to(test_grove).as_posix() for p in (table, data)]
	table.write_text(
		"# LocalDb Seed LocalDb Table\n\n---\n\n## `@GroveDb Seed` LocalDb Table\n\n"
		"### title\n\n#### type\n\nstring\n"
	)
	data.write_text('[{"title": "First"}]')
	version_control_py_module.commit_paths(paths, message="Give a note its title")

	def install(name: str) -> tuple:
		path = tmp_path / name
		monkeypatch.setattr(localdb_connection_py_module, "DEFAULT_DB_PATH", path)
		grovedb_migrate_py_module.migrate()
		grovedb_seed_py_module.seed(database_table="localdb_seed")
		conn = sqlite3.connect(path)
		try:
			return conn.execute("SELECT * FROM localdb_seed").fetchone()
		finally:
			conn.close()

	assert install("first.db") == (1, "First")
	table.write_text(table.read_text() + "\n### rank\n\n#### type\n\ninteger\n")
	data.write_text('[{"title": "Second", "rank": 3}]')
	assert install("saved.db") == (1, "First")
	version_control_py_module.commit_paths(paths, message="Give a note a rank")
	assert install("committed.db") == (1, "Second", 3)


def test_discovery_covers_every_concept_kind(monkeypatch) -> None:
	calls: list[dict] = []

	def fake_probe(**kwargs) -> dict:
		calls.append(kwargs)
		return {"system_probe_records": [{"concept": "Daily Note", "path": "x.json", "concept_kind": "subconcept", "text": "[]"}]}

	monkeypatch.setattr(system_probe_py_module, "probe_system", fake_probe)
	targets = grovedb_seed_py_module._probe_seed_targets([])
	assert [database_table for _, database_table, _ in targets] == ["daily_note"]
	assert "concept_kind" not in calls[0]

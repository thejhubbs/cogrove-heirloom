import json
import sqlite3
from pathlib import Path

import pytest

import concept_py_module
import grovedb_connection_py_module
import grovedb_migrate_py_module
import grovedb_seed_py_module
import version_control_py_module
import system_probe_py_module


@pytest.fixture
def db(tmp_path, monkeypatch):
	path = tmp_path / "grovedb.db"
	conn = sqlite3.connect(str(path))
	conn.execute(
		'CREATE TABLE "note" (id INTEGER PRIMARY KEY AUTOINCREMENT, '
		'"title" TEXT, "rank" INTEGER DEFAULT 7, "done" INTEGER DEFAULT 0)'
	)
	conn.commit()
	conn.close()
	monkeypatch.setattr(grovedb_connection_py_module, "DEFAULT_DB_PATH", path)
	monkeypatch.setattr(
		grovedb_connection_py_module,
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
			"concept": "Note", "facet_chain": ["grovedb_seed_data"],
			"path": "Note GroveDb Seed Data.json", "text": json.dumps(entries),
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


@pytest.mark.parametrize("at_root", [False, True], ids=["workflow", "application"])
def test_a_new_database_takes_its_columns_and_first_rows_from_the_commit(
	test_grove: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, at_root: bool,
) -> None:
	owner = concept_py_module.grove_promise_facet() if at_root else concept_py_module.path_to_file("GroveDb Seed")
	table_name = concept_py_module.Concept.parse(owner).to_programmatic()
	table = owner.with_name(f"{owner.stem} GroveDb Table.mdai")
	data = owner.with_name(f"{owner.stem} GroveDb Seed Data.json")
	paths = [p.relative_to(test_grove).as_posix() for p in (table, data)]
	table.write_text(
		f"# {owner.stem} GroveDb Table\n\n---\n\n## `@{owner.stem}` GroveDb Table\n\n"
		"### title\n\n#### type\n\nstring\n"
	)
	data.write_text('[{"title": "First"}]')
	version_control_py_module.commit_paths(paths, message="Give a note its title")

	def install(name: str, *, only: str | None = None) -> tuple:
		path = tmp_path / name
		monkeypatch.setattr(grovedb_connection_py_module, "DEFAULT_DB_PATH", path)
		grovedb_migrate_py_module.migrate()
		seeded = grovedb_seed_py_module.seed(database_table=only)
		assert seeded["database_tables"][table_name]["inserted"] == 1
		conn = sqlite3.connect(path)
		try:
			return conn.execute(f"SELECT * FROM {grovedb_connection_py_module.quote_ident(table_name)}").fetchone()
		finally:
			conn.close()

	assert install("first.db") == (1, "First")
	again = grovedb_seed_py_module.seed(database_table=table_name)
	assert again["database_tables"][table_name]["status"] == "skipped"
	table.write_text(table.read_text() + "\n### rank\n\n#### type\n\ninteger\n")
	data.write_text('[{"title": "Second", "rank": 3}]')
	assert install("saved.db", only=table_name) == (1, "First")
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

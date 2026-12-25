import sqlite3
from pathlib import Path

import pytest

import localdb_connection_py_module
import grovedb_rename_table_py_module


@pytest.fixture
def db(tmp_path, monkeypatch):
	path = tmp_path / "localdb.db"
	conn = sqlite3.connect(str(path))
	conn.execute(
		'CREATE TABLE "note" (id INTEGER PRIMARY KEY AUTOINCREMENT, "title" TEXT UNIQUE) STRICT'
	)
	conn.executemany('INSERT INTO "note" ("title") VALUES (?)', [("a",), ("b",), ("c",)])
	conn.execute('DELETE FROM "note" WHERE "title" = ?', ("c",))
	conn.commit()
	conn.close()
	monkeypatch.setattr(localdb_connection_py_module, "DEFAULT_DB_PATH", path)
	monkeypatch.setattr(localdb_connection_py_module, "collect_database_table_metadata", lambda: {"memo": {}, "busy": {}})
	return path


def _query(path: Path, *, sql: str) -> list[tuple]:
	conn = sqlite3.connect(str(path))
	try:
		return conn.execute(sql).fetchall()
	finally:
		conn.close()


def test_rename_keeps_rows_ids_and_constraints(db) -> None:
	result = grovedb_rename_table_py_module.rename_table(database_table="note", new_name="memo")

	assert _query(db, sql='SELECT id, "title" FROM "memo" ORDER BY id') == [(1, "a"), (2, "b")]
	assert _query(db, sql="SELECT seq FROM sqlite_sequence WHERE name = 'memo'") == [(3,)]
	conn = sqlite3.connect(str(db))
	with pytest.raises(sqlite3.IntegrityError):
		conn.execute('INSERT INTO "memo" ("title") VALUES (?)', ("a",))
	conn.close()
	assert _query(Path(result["snapshot"]), sql='SELECT COUNT(*) FROM "note"') == [(2,)]


def test_an_empty_database_table_under_the_new_name_gives_way(db) -> None:
	conn = sqlite3.connect(str(db))
	conn.execute('CREATE TABLE "memo" (id INTEGER PRIMARY KEY AUTOINCREMENT, "title" TEXT)')
	conn.commit()
	conn.close()
	grovedb_rename_table_py_module.rename_table(database_table="note", new_name="memo")
	assert _query(db, sql='SELECT COUNT(*) FROM "memo"') == [(2,)]


@pytest.mark.parametrize(
	("database_table", "new_name", "message"),
	[
		("missing", "memo", "does not exist"),
		("note", "note", "already has that name"),
		("note", "busy", "already exists and has rows"),
		("note", "undeclared", "No `@LocalDb Table` declares"),
		("note", "", "No `@LocalDb Table` declares"),
		("sqlite_sequence", "memo", "SQLite's own"),
	],
)
def test_refusals_change_nothing(db, database_table, new_name, message) -> None:
	conn = sqlite3.connect(str(db))
	conn.execute('CREATE TABLE "busy" (id INTEGER PRIMARY KEY AUTOINCREMENT, "x" TEXT)')
	conn.execute('INSERT INTO "busy" ("x") VALUES (?)', ("kept",))
	conn.commit()
	conn.close()
	with pytest.raises(ValueError, match=message):
		grovedb_rename_table_py_module.rename_table(database_table=database_table, new_name=new_name)
	assert _query(db, sql='SELECT COUNT(*) FROM "note"') == [(2,)]
	assert _query(db, sql='SELECT "x" FROM "busy"') == [("kept",)]

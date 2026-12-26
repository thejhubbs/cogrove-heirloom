import sqlite3
from pathlib import Path

import pytest

import grovedb_connection_py_module
import grovedb_drop_table_py_module


@pytest.fixture
def db(tmp_path, monkeypatch):
	path = tmp_path / "grovedb.db"
	conn = sqlite3.connect(str(path))
	conn.execute('CREATE TABLE "note" (id INTEGER PRIMARY KEY AUTOINCREMENT, "title" TEXT)')
	conn.execute('INSERT INTO "note" ("title") VALUES (?)', ("a",))
	conn.commit()
	conn.close()
	monkeypatch.setattr(grovedb_connection_py_module, "DEFAULT_DB_PATH", path)
	return path


def _database_tables(path: Path) -> list[str]:
	conn = sqlite3.connect(str(path))
	try:
		return [row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")]
	finally:
		conn.close()


def test_drop_table_snapshots_first(db) -> None:
	result = grovedb_drop_table_py_module.drop_table(database_table="note")
	assert "note" not in _database_tables(db)
	assert "note" in _database_tables(Path(result["snapshot"]))


def test_unknown_database_table_is_refused(db) -> None:
	with pytest.raises(ValueError, match="does not exist"):
		grovedb_drop_table_py_module.drop_table(database_table="missing")

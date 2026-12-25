import os
import sqlite3
from pathlib import Path

import pytest

import localdb_connection_py_module
import grovedb_data_backup_py_module
import localdb_data_restore_py_module


@pytest.fixture
def db(tmp_path, monkeypatch):
	path = tmp_path / "localdb.db"
	conn = sqlite3.connect(str(path))
	conn.execute('CREATE TABLE "note" (id INTEGER PRIMARY KEY AUTOINCREMENT, "title" TEXT)')
	conn.executemany('INSERT INTO "note" ("title") VALUES (?)', [("a",), ("b",)])
	conn.commit()
	conn.close()
	monkeypatch.setattr(localdb_connection_py_module, "DEFAULT_DB_PATH", path)
	return path


def _titles(path: Path) -> list[str]:
	conn = sqlite3.connect(str(path))
	try:
		return [row[0] for row in conn.execute('SELECT "title" FROM "note" ORDER BY id')]
	finally:
		conn.close()


def test_restore_round_trip_keeps_a_safety_snapshot(db) -> None:
	snapshot = Path(grovedb_data_backup_py_module.backup_data()["backup_path"])
	conn = sqlite3.connect(str(db))
	conn.execute('DELETE FROM "note"')
	conn.commit()
	conn.close()

	result = localdb_data_restore_py_module.restore_data(snapshot=snapshot.name)

	snapshots = db.parent / ".snapshots"
	assert result["restored_from"] == str(snapshots / snapshot.name)
	assert Path(result["safety_snapshot"]).parent == snapshots
	assert _titles(db) == ["a", "b"]
	assert _titles(Path(result["safety_snapshot"])) == []


def test_missing_snapshot_is_refused(db) -> None:
	with pytest.raises(ValueError, match="Snapshot not found"):
		localdb_data_restore_py_module.restore_data(snapshot="localdb-19990101.db")


def test_open_live_database_is_refused_not_waited_on(db) -> None:
	snapshot = Path(grovedb_data_backup_py_module.backup_data()["backup_path"])
	reader = sqlite3.connect(str(db))
	try:
		reader.execute("BEGIN")
		reader.execute('SELECT COUNT(*) FROM "note"').fetchone()
		with pytest.raises(ValueError, match="open in another process"):
			localdb_data_restore_py_module.restore_data(snapshot=snapshot.name)
	finally:
		reader.close()
	assert not db.with_name(db.name + ".tmp").exists()


def test_corrupt_snapshot_leaves_live_database_untouched(db, tmp_path) -> None:
	junk = tmp_path / "junk.db"
	junk.write_bytes(b"not a database" * 100)
	with pytest.raises(ValueError, match="not a usable database"):
		localdb_data_restore_py_module.restore_data(snapshot=junk)
	assert _titles(db) == ["a", "b"]


def test_a_busy_database_is_refused_before_any_swap(db, monkeypatch) -> None:
	# Stands in for Linux and macOS, where replacing an open file succeeds.
	snapshot = Path(grovedb_data_backup_py_module.backup_data()["backup_path"])
	swapped: list = []
	real_replace = os.replace

	def replace(src, dst) -> None:
		if Path(dst) == db:
			swapped.append(dst)
		else:
			real_replace(src, dst)

	monkeypatch.setattr(os, "replace", replace)
	writer = sqlite3.connect(str(db), isolation_level=None)
	try:
		writer.execute("BEGIN IMMEDIATE")
		with pytest.raises(ValueError, match="open in another process"):
			localdb_data_restore_py_module.restore_data(snapshot=snapshot.name)
	finally:
		writer.close()
	assert swapped == []

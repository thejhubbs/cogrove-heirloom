import os
import sqlite3
from datetime import datetime
from pathlib import Path

import pytest

import localdb_connection_py_module
import grovedb_data_backup_py_module


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# A writer backs up a notebook each morning and tries several restores to find a lost note.

# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------

# The writer can open the backup and read all the notes.
def test_snapshots_with_sqlite_backup(db, tmp_path) -> None:
	result = grovedb_data_backup_py_module.backup_data(
		backup_dir=tmp_path / "snapshots",
		now=datetime(2026, 1, 2),
	)
	snapshot = tmp_path / "snapshots/localdb-20260102.db"
	assert result["backup_path"] == str(snapshot)
	assert not snapshot.with_name(snapshot.name + ".tmp").exists()
	conn = sqlite3.connect(str(snapshot))
	try:
		assert conn.execute('SELECT COUNT(*) FROM "note"').fetchone()[0] == 3
	finally:
		conn.close()


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

# The writer looks beside the notebook for the morning copy.
def test_snapshots_land_in_snapshots_beside_the_database(db) -> None:
	result = grovedb_data_backup_py_module.backup_data(now=datetime(2026, 1, 2))
	snapshot = db.parent / ".snapshots/localdb-20260102.db"
	assert grovedb_data_backup_py_module.default_backup_dir() == db.parent / ".snapshots"
	assert result["backup_path"] == str(snapshot)
	assert snapshot.is_file()
	assert "Artifacts" not in snapshot.parts


# A change to the table starts just as the morning backup finishes.
def test_safety_snapshot_never_overwrites_the_daily(db, tmp_path) -> None:
	now = datetime(2026, 1, 2, 3, 4, 5)
	daily = grovedb_data_backup_py_module.backup_data(backup_dir=tmp_path, now=now)
	safety = grovedb_data_backup_py_module.backup_data(
		backup_dir=tmp_path, now=now, reason="migrate"
	)
	assert daily["backup_path"] != safety["backup_path"]
	assert safety["backup_path"].endswith("localdb-20260102-030405-before-migrate.db")


# Copying an old file back into the folder gives it the latest modification time.
@pytest.mark.parametrize("reason", [None, "restore"])
def test_retention_follows_the_snapshot_even_after_copying_an_old_file(db, tmp_path, reason) -> None:
	keep = grovedb_data_backup_py_module.KEEP_SNAPSHOTS
	folder = tmp_path / "snapshots"
	paths = []
	for n in range(1, keep + 1):
		when = datetime(2026, 1, n) if reason is None else datetime(2026, 1, 1, 0, 0, n)
		result = grovedb_data_backup_py_module.backup_data(backup_dir=folder, now=when, reason=reason)
		paths.append(Path(result["backup_path"]))
		os.utime(paths[-1], (n, n))
	os.utime(paths[0], (keep + 1, keep + 1))
	result = grovedb_data_backup_py_module.backup_data(backup_dir=folder, now=datetime(2026, 2, 1), reason=reason)
	assert result["pruned"] == [paths[0].name]
	assert len(list(folder.glob("localdb-*.db"))) == keep


# A batch of restores can fill the entire safety history in one second.
def test_repeated_restores_in_one_second_keep_distinct_safety_snapshots(db) -> None:
	when = datetime(2026, 1, 2, 3, 4, 5)
	keep = grovedb_data_backup_py_module.KEEP_SNAPSHOTS
	paths = []
	for _ in range(keep + 2):
		result = grovedb_data_backup_py_module.backup_data(now=when, reason="restore")
		assert not result["overwritten"]
		paths.append(Path(result["backup_path"]))
	assert len(set(paths)) == len(paths)
	assert set(paths[-keep:]) == set(paths[0].parent.glob("localdb-*.db"))


# The clock has gone back and a restore would have no way back.
def test_a_safety_snapshot_must_survive_retention(db) -> None:
	for second in range(grovedb_data_backup_py_module.KEEP_SNAPSHOTS):
		grovedb_data_backup_py_module.backup_data(now=datetime(2026, 1, 2, 3, 0, second), reason="restore")
	with pytest.raises(ValueError, match="pruned immediately"):
		grovedb_data_backup_py_module.backup_data(now=datetime(2026, 1, 1), reason="restore")


# The writer takes a fresh copy after adding a note at noon.
def test_the_daily_snapshot_is_replaced_on_a_second_run_that_day(db) -> None:
	first = grovedb_data_backup_py_module.backup_data(now=datetime(2026, 1, 2, 3))
	later = grovedb_data_backup_py_module.backup_data(now=datetime(2026, 1, 2, 12))
	assert later["backup_path"] == first["backup_path"]
	assert later["overwritten"]


# Trying several restores leaves the morning copies available.
def test_safety_snapshots_never_push_out_the_dailies(db, tmp_path) -> None:
	keep = grovedb_data_backup_py_module.KEEP_SNAPSHOTS
	for day in range(1, 4):
		daily = tmp_path / f"localdb-202501{day:02d}.db"
		daily.write_bytes(b"")
		os.utime(daily, (day, day))
	for n in range(keep + 1):
		grovedb_data_backup_py_module.backup_data(
			backup_dir=tmp_path,
			now=datetime(2025, 2, 1, 0, 0, n),
			reason="restore",
		)
	names = {p.name for p in tmp_path.glob("localdb-*.db")}
	assert {"localdb-20250101.db", "localdb-20250102.db", "localdb-20250103.db"} <= names
	assert len([n for n in names if "-before-" in n]) == keep


# The writer is still reading the oldest copy when the next backup runs.
def test_an_open_old_snapshot_does_not_fail_the_backup(db, tmp_path) -> None:
	keep = grovedb_data_backup_py_module.KEEP_SNAPSHOTS
	for day in range(1, keep + 1):
		old = tmp_path / f"localdb-202501{day:02d}.db"
		old.write_bytes(b"")
		os.utime(old, (day, day))
	with open(tmp_path / "localdb-20250101.db", "rb"):
		result = grovedb_data_backup_py_module.backup_data(backup_dir=tmp_path)
	assert result["status"] == "ok"


# ---------------------------------------------------------------------------
# Private Unit Tests
# ---------------------------------------------------------------------------

# Each ordering and naming case is visible through backup_data.

# ---------------------------------------------------------------------------
# Integration Tests
# ---------------------------------------------------------------------------

# The restore tests cover the use of a safety snapshot during a restore.

# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

@pytest.fixture
def db(tmp_path, monkeypatch):
	path = tmp_path / "localdb.db"
	conn = sqlite3.connect(str(path))
	conn.execute('CREATE TABLE "note" (id INTEGER PRIMARY KEY AUTOINCREMENT, "title" TEXT)')
	conn.executemany('INSERT INTO "note" ("title") VALUES (?)', [("a",), ("b",), ("c",)])
	conn.commit()
	conn.close()
	monkeypatch.setattr(localdb_connection_py_module, "DEFAULT_DB_PATH", path)
	return path

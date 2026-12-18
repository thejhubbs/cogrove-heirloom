import os
import sqlite3
from datetime import datetime
from pathlib import Path

import localdb_connection_py_module

KEEP_SNAPSHOTS = 14


def default_backup_dir() -> Path:
	# Beside the live file, so a relocated database keeps its snapshots.
	return Path(localdb_connection_py_module.DEFAULT_DB_PATH).parent / ".snapshots"


def _snapshot_name(when: datetime, *, reason: str | None) -> str:
	if reason is None:
		return f"localdb-{when.strftime('%Y%m%d')}.db"
	return f"localdb-{when.strftime('%Y%m%d-%H%M%S')}-before-{reason}.db"


def _is_safety_snapshot(path: Path) -> bool:
	return "-before-" in path.name


def _prune(backup_dir: Path, *, safety: bool) -> list[str]:
	# Each kind keeps its own newest KEEP_SNAPSHOTS: a burst of safety
	# snapshots, such as repeated restores while hunting for a good state,
	# must not push out the daily history being searched.
	snapshots = sorted(
		(p for p in backup_dir.glob("localdb-*.db") if _is_safety_snapshot(p) == safety),
		key=lambda p: p.stat().st_mtime,
		reverse=True,
	)
	pruned: list[str] = []
	for old in snapshots[KEEP_SNAPSHOTS:]:
		old.unlink()
		pruned.append(old.name)
	return pruned


def backup_data(
	*,
	backup_dir: Path | None = None,
	now: datetime | None = None,
	reason: str | None = None,
) -> dict:
	db_path = Path(localdb_connection_py_module.DEFAULT_DB_PATH)

	if backup_dir is None:
		backup_dir = default_backup_dir()
	backup_dir = Path(backup_dir)

	if now is None:
		now = datetime.now()

	if not db_path.is_file():
		raise ValueError(
			f"LocalDb Data file not found: {db_path}. "
			"Run migrate first so localdb.db exists."
		)

	backup_dir.mkdir(parents=True, exist_ok=True)
	dest = backup_dir / _snapshot_name(now, reason=reason)
	overwritten = dest.is_file()
	# sqlite's online backup, not a file copy: a copy of a database
	# mid-write can be torn. Swapped in so a failure keeps the old snapshot.
	tmp = dest.with_name(dest.name + ".tmp")
	source = sqlite3.connect(str(db_path))
	try:
		target = sqlite3.connect(str(tmp))
		try:
			source.backup(target)
		finally:
			target.close()
	finally:
		source.close()
	os.replace(tmp, dest)

	return {
		"status": "ok",
		"source": str(db_path),
		"backup_path": str(dest),
		"overwritten": overwritten,
		"pruned": _prune(backup_dir, safety=reason is not None),
	}

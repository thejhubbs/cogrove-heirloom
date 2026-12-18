import os
import sqlite3
from pathlib import Path

import localdb_connection_py_module
import localdb_data_backup_py_module


def _resolve_snapshot(snapshot: str | Path) -> Path:
	path = Path(snapshot)
	if not path.is_absolute():
		path = localdb_data_backup_py_module.default_backup_dir() / path
	if not path.is_file():
		raise ValueError(f"Snapshot not found: {path}")
	return path


def _stage_snapshot(path: Path, *, staged: Path) -> None:
	source = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
	try:
		try:
			verdict = source.execute("PRAGMA integrity_check").fetchone()[0]
		except sqlite3.DatabaseError as exc:
			raise ValueError(f"Snapshot is not a usable database: {path} ({exc})") from exc
		if verdict != "ok":
			raise ValueError(f"Snapshot failed its integrity check: {path} ({verdict})")
		target = sqlite3.connect(str(staged))
		try:
			source.backup(target)
		finally:
			target.close()
	finally:
		source.close()


def _refuse_if_in_use(db_path: Path) -> None:
	# An exclusive lock is refused while any other connection is reading or
	# writing. The replace below would slip under that connection, losing
	# its writes to the old file, so this check is what stops it.
	probe = sqlite3.connect(str(db_path), timeout=0, isolation_level=None)
	try:
		probe.execute("BEGIN EXCLUSIVE")
		probe.execute("ROLLBACK")
	except sqlite3.OperationalError as exc:
		raise ValueError(
			f"LocalDb Data is open in another process; close it and retry. ({exc})"
		) from exc
	finally:
		probe.close()


def restore_data(*, snapshot: str | Path) -> dict:
	path = _resolve_snapshot(snapshot)
	db_path = Path(localdb_connection_py_module.DEFAULT_DB_PATH)
	# A leftover journal would be replayed onto the restored file.
	if db_path.with_name(db_path.name + "-journal").exists():
		raise ValueError(
			f"LocalDb Data has an unfinished write journal beside {db_path}; "
			"open the database once to recover it, then retry."
		)
	db_path.parent.mkdir(parents=True, exist_ok=True)
	# Staged beside the live file before the safety snapshot, whose pruning
	# may delete the source snapshot.
	staged = db_path.with_name(db_path.name + ".tmp")
	try:
		_stage_snapshot(path, staged=staged)
		safety = None
		if db_path.is_file():
			safety = localdb_data_backup_py_module.backup_data(
				reason="restore",
			)["backup_path"]
			_refuse_if_in_use(db_path)
		try:
			os.replace(staged, db_path)
		except PermissionError as exc:
			raise ValueError(
				f"LocalDb Data is open in another process; close it and retry. ({exc})"
			) from exc
	finally:
		staged.unlink(missing_ok=True)

	return {
		"status": "ok",
		"restored_from": str(path),
		"safety_snapshot": safety,
	}

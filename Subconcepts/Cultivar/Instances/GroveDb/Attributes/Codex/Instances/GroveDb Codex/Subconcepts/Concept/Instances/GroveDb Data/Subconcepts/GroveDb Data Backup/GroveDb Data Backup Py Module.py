import os
import re
import sqlite3
import tempfile
from contextlib import closing
from datetime import datetime
from pathlib import Path

import grovedb_connection_py_module

KEEP_SNAPSHOTS = 14

_DAILY = re.compile(r"grovedb-([0-9]{8})\.db")
_SAFETY = re.compile(r"grovedb-([0-9]{8}-[0-9]{6})(?:-([0-9]+))?-before-.+\.db")


def default_backup_dir() -> Path:
	# Beside the live file, so a relocated database keeps its snapshots.
	return Path(grovedb_connection_py_module.DEFAULT_DB_PATH).parent / ".snapshots"


def _snapshots(backup_dir: Path, *, safety: bool) -> list[tuple[str, int, Path]]:
	# Copying a snapshot can change its modification time without changing the day it covers.
	pattern = _SAFETY if safety else _DAILY
	snapshots = []
	for path in backup_dir.glob("grovedb-*.db"):
		match = pattern.fullmatch(path.name)
		if match and path.is_file():
			sequence = int(match[2] or 1) if safety else 1
			snapshots.append((match[1], sequence, path))
	return sorted(snapshots, reverse=True)


def _save_safety_snapshot(tmp: Path, *, backup_dir: Path, now: datetime, reason: str) -> Path:
	stamp = now.strftime("%Y%m%d-%H%M%S")
	snapshots = _snapshots(backup_dir, safety=True)
	if len(snapshots) >= KEEP_SNAPSHOTS and snapshots[KEEP_SNAPSHOTS - 1][0] > stamp:
		raise ValueError("This safety snapshot would be pruned immediately. Check the clock and snapshot dates.")
	# The first snapshot of this second may already have been pruned.
	sequence = 1 + max((n for taken, n, _ in snapshots if taken == stamp), default=0)
	while True:
		suffix = f"-{sequence}" if sequence > 1 else ""
		dest = backup_dir / f"grovedb-{stamp}{suffix}-before-{reason}.db"
		try:
			# Publish the complete snapshot only if another writer hasn't claimed its name.
			os.link(tmp, dest)
			return dest
		except FileExistsError:
			sequence += 1


def _prune(backup_dir: Path, *, safety: bool) -> list[str]:
	pruned: list[str] = []
	for _, _, old in _snapshots(backup_dir, safety=safety)[KEEP_SNAPSHOTS:]:
		old.unlink(missing_ok=True)
		pruned.append(old.name)
	return pruned


def backup_data(
	*,
	backup_dir: Path | None = None,
	now: datetime | None = None,
	reason: str | None = None,
) -> dict:
	db_path = Path(grovedb_connection_py_module.DEFAULT_DB_PATH)

	if backup_dir is None:
		backup_dir = default_backup_dir()
	backup_dir = Path(backup_dir)

	if now is None:
		now = datetime.now()

	if not db_path.is_file():
		raise ValueError(
			f"GroveDb Data file not found: {db_path}. "
			"Run migrate first so grovedb.db exists."
		)

	backup_dir.mkdir(parents=True, exist_ok=True)
	with tempfile.TemporaryDirectory(dir=backup_dir) as staging:
		tmp = Path(staging) / "snapshot.db"
		with closing(sqlite3.connect(db_path)) as source, closing(sqlite3.connect(tmp)) as target:
			source.backup(target)
		if reason is None:
			dest = backup_dir / f"grovedb-{now:%Y%m%d}.db"
			overwritten = dest.is_file()
			os.replace(tmp, dest)
		else:
			dest = _save_safety_snapshot(tmp, backup_dir=backup_dir, now=now, reason=reason)
			overwritten = False

	return {
		"status": "ok",
		"source": str(db_path),
		"backup_path": str(dest),
		"overwritten": overwritten,
		"pruned": _prune(backup_dir, safety=reason is not None),
	}

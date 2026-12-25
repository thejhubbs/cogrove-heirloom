import json
import sqlite3
import sys
from pathlib import Path

import py_bootstrap

import localdb_connection_py_module
import localdb_insert_py_module
import system_probe_py_module
import py_lib_py_module
from localdb_lifecycle_py_module import database


# ---------------------------------------------------------------------------
# Discovery
# ---------------------------------------------------------------------------

def _probe_seed_targets(records: list[dict]) -> list[tuple[Path, str, str]]:
	payload = system_probe_py_module.probe_system(
		facet=["localdb_seed_data"], system_probe_records=records,
	)
	targets: list[tuple[Path, str, str]] = []
	for system_probe_record in payload["system_probe_records"]:
		if system_probe_record.get("structural_error"):
			continue
		concept = system_probe_record.get("concept")
		if not concept:
			continue
		abs_path = py_bootstrap.GROVE_FOLDER_ROOT / system_probe_record["path"]
		targets.append((abs_path, py_lib_py_module.identifier_from_concept(concept), system_probe_record["text"]))
	return targets


# ---------------------------------------------------------------------------
# Row building
# ---------------------------------------------------------------------------

def _build_seed_row(entry: dict, *, col_meta: dict[str, dict]) -> dict:
	unknown = [key for key in entry if key != "id" and key not in col_meta]
	if unknown:
		raise ValueError(
			f"Unknown column(s) {', '.join(unknown)}. Known: {', '.join(sorted(col_meta))}"
		)
	# A column the entry leaves out is left out of the row, for its default in
	# the `@Database Table` to fill.
	row = {
		col_name: localdb_connection_py_module.coerce_value(
			col_name, declared_type=meta["declared_type"], raw=entry[col_name]
		)
		for col_name, meta in col_meta.items()
		if col_name in entry
	}
	if entry.get("id") is not None:
		row["id"] = localdb_connection_py_module.coerce_value("id", declared_type="integer", raw=entry["id"])
	return row


def _dedupe_seed_entries(entries: list[dict]) -> tuple[list[dict], int]:
	seen: dict[str, dict] = {}
	for entry in entries:
		key = json.dumps(entry, sort_keys=True)
		seen[key] = entry
	unique = list(seen.values())
	return unique, len(entries) - len(unique)


def _load_seed_rows(
	seed_path: Path,
	*,
	text: str,
	col_meta: dict[str, dict],
	limit: int | None = None,
) -> tuple[list[dict], int, int]:
	try:
		entries = json.loads(text)
	except json.JSONDecodeError as exc:
		raise ValueError(f"Invalid JSON in seed file '{seed_path}': {exc}") from exc

	if not isinstance(entries, list) or not all(isinstance(e, dict) for e in entries):
		raise ValueError(
			f"Seed file '{seed_path}' must contain a JSON array of objects."
		)

	unique_entries, duplicates_removed = _dedupe_seed_entries(entries)
	if limit is not None:
		unique_entries = unique_entries[:limit]
	rows: list[dict] = []
	for index, entry in enumerate(unique_entries):
		try:
			rows.append(_build_seed_row(entry, col_meta=col_meta))
		except (TypeError, ValueError) as exc:
			raise ValueError(f"Seed file '{seed_path}', entry {index}: {exc}") from exc
	return rows, len(entries), duplicates_removed


# ---------------------------------------------------------------------------
# Progress
# ---------------------------------------------------------------------------

def _emit_seed_progress(pct: int, *, done: int, total: int) -> None:
	bar_width = 20
	filled = pct * bar_width // 100
	bar = "=" * filled + "-" * (bar_width - filled)
	print(f"seed [{bar}] {pct}% ({done}/{total})", file=sys.stderr)


class _SeedProgress:
	def __init__(self, total: int) -> None:
		self.total = total
		self.done = 0
		self._next_pct = 10

	def step(self) -> None:
		self.done += 1
		if self.total <= 0:
			return
		current_pct = self.done * 100 // self.total
		while self._next_pct <= 100 and current_pct >= self._next_pct:
			_emit_seed_progress(self._next_pct, done=self.done, total=self.total)
			self._next_pct += 10


# ---------------------------------------------------------------------------
# Seed
# ---------------------------------------------------------------------------

def seed(
	*,
	database_table: str | None = None,
	limit: int | None = None,
) -> dict:
	# Zero is refused, not read as "no rows": Get List reads it as "no
	# limit", and a seed that loads nothing is never what was asked for.
	if limit is not None and limit < 1:
		raise ValueError(f"limit must be 1 or more, got {limit}.")

	records = system_probe_py_module.scan_system_probe_records(include_text=True)
	database_table_meta = localdb_connection_py_module.collect_database_table_metadata(system_probe_records=records)
	targets = _probe_seed_targets(records)

	def seed_callback(
		*,
		conn: sqlite3.Connection,
		database_table: str | None,
		limit: int | None,
	) -> dict:
		results: dict[str, dict] = {}
		pending: list[tuple[Path, str, list[dict], int, int]] = []

		for seed_path, database_table_name, text in targets:
			if database_table is not None and database_table_name != database_table:
				continue
			if database_table_name not in database_table_meta:
				raise ValueError(
					f"Seed file '{seed_path}' targets `@Database Table` '{database_table_name}', "
					f"but no `@LocalDb Table` declares that `@Database Table`."
				)
			if localdb_connection_py_module.database_table_row_count(conn, database_table=database_table_name) > 0:
				results[database_table_name] = {
					"status": "skipped",
					"reason": "`@Database Table` already has rows",
					"seed_path": str(seed_path),
				}
				continue
			rows, total_entries, duplicates_removed = _load_seed_rows(
				seed_path, text=text, col_meta=database_table_meta[database_table_name], limit=limit
			)
			pending.append((seed_path, database_table_name, rows, total_entries, duplicates_removed))

		progress = _SeedProgress(sum(len(rows) for _, _, rows, _, _ in pending))
		for seed_path, database_table_name, rows, total_entries, duplicates_removed in pending:
			for row in rows:
				localdb_insert_py_module.insert_row(
					conn=conn, database_table=database_table_name, row_dict=row
				)
				progress.step()
			results[database_table_name] = {
				"status": "seeded",
				"seed_path": str(seed_path),
				"total_entries": total_entries,
				"duplicates_removed": duplicates_removed,
				"inserted": len(rows),
			}

		if database_table is not None and database_table not in results:
			raise ValueError(
				f"No LocalDb Seed Data file found for `@Database Table` '{database_table}'."
			)

		return {"database_tables": results}

	return database(
		callback_function=seed_callback,
		callback_args={
			"database_table": database_table,
			"limit": limit,
		},
	)

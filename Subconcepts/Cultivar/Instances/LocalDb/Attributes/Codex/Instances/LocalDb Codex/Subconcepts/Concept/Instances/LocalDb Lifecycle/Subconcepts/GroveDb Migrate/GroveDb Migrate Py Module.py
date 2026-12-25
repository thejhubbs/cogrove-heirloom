import sqlite3

import grovedb_connection_py_module
import grovedb_data_backup_py_module

# A STRICT `@Database Table`, which refuses a value its column's type can't hold.
_MIN_SQLITE = (3, 37, 0)


# ---------------------------------------------------------------------------
# Column definitions
# ---------------------------------------------------------------------------

# A checked type is its storage type under a CHECK that refuses every value
# the type does not hold. strftime gives NULL for text it cannot read as a
# time, and gives a readable one back in the one accepted spelling. The
# modifier makes it work the date out, so February 30 comes back as March 2
# and is refused; without one it echoes the fields it parsed.
_TYPE_CHECKS: dict[str, str] = {
	"bool": "{column} IN (0, 1)",
	"datetime": "{column} IS strftime('%Y-%m-%dT%H:%M:%S', {column}, '+0 days')",
}


def _type_check(column: str, *, declared_type: str) -> str:
	condition = _TYPE_CHECKS[declared_type].format(column=grovedb_connection_py_module.quote_ident(column))
	return f"CHECK ({condition})"


def _default_sql(value: str | int | float | None) -> str | None:
	# The text SQLite keeps for the default and gives back in table_info.
	if value is None:
		return None
	if isinstance(value, str):
		return "'" + value.replace("'", "''") + "'"
	return repr(value)


def _column_def(column: str, *, meta: dict) -> str:
	parts = [grovedb_connection_py_module.quote_ident(column), meta["sqlite_type"]]
	if meta["declared_type"] in _TYPE_CHECKS:
		parts.append(_type_check(column, declared_type=meta["declared_type"]))
	if meta["unique"]:
		parts.append("UNIQUE")
	if meta["default"] is not None:
		parts.append(f"DEFAULT {_default_sql(meta['default'])}")
	return " ".join(parts)


def _check_defaults(
	conn: sqlite3.Connection,
	*,
	database_table: str,
	desired_cols: dict[str, dict],
) -> None:
	# SQLite takes any default into the DDL and refuses it only once a row
	# takes it, so a checked type's default is put to that type's CHECK here.
	for column, meta in desired_cols.items():
		check = _TYPE_CHECKS.get(meta["declared_type"])
		if check is None or meta["default"] is None:
			continue
		passes = conn.execute(
			f"SELECT {check.format(column=':value')}", {"value": meta["default"]}
		).fetchone()[0]
		if not passes:
			raise ValueError(
				f"Column '{column}' in `@Database Table` '{database_table}' declares the default "
				f"{meta['default']!r}, which a {meta['declared_type']} column refuses."
			)


def _desired_kinds(desired_cols: dict[str, dict]) -> dict[str, str]:
	return {
		column: (
			meta["declared_type"].upper()
			if meta["declared_type"] in _TYPE_CHECKS
			else meta["sqlite_type"]
		)
		for column, meta in desired_cols.items()
	}


def _live_kind(column: str, *, sqlite_type: str, sql: str) -> str:
	# LocalDb writes the DDL of every `@Database Table`, so a checked column is
	# the one whose own CHECK text appears in it.
	for declared_type in _TYPE_CHECKS:
		if _type_check(column, declared_type=declared_type) in sql:
			return declared_type.upper()
	return sqlite_type.upper()


def _live_kinds(conn: sqlite3.Connection, *, database_table: str) -> dict[str, str]:
	sql = conn.execute(
		"SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?", (database_table,)
	).fetchone()[0]
	return {
		column: _live_kind(column, sqlite_type=sqlite_type, sql=sql)
		for column, sqlite_type in grovedb_connection_py_module.live_schema(conn, database_table=database_table).items()
	}


def _live_defaults(conn: sqlite3.Connection, *, database_table: str) -> dict[str, str | None]:
	return {
		row[1]: row[4]
		for row in conn.execute(f"PRAGMA table_info({grovedb_connection_py_module.quote_ident(database_table)})")
	}


def _is_strict(conn: sqlite3.Connection, *, database_table: str) -> bool:
	row = conn.execute(
		"SELECT strict FROM pragma_table_list WHERE schema = 'main' AND name = ?",
		(database_table,),
	).fetchone()
	return bool(row and row[0])


# ---------------------------------------------------------------------------
# Planning
# ---------------------------------------------------------------------------

def _plan_database_table(
	conn: sqlite3.Connection,
	*,
	database_table: str,
	desired_cols: dict[str, dict],
) -> dict:
	_check_defaults(conn, database_table=database_table, desired_cols=desired_cols)
	if not grovedb_connection_py_module.database_table_exists(conn, database_table=database_table):
		return {
			"status": "created",
			"added": list(desired_cols),
			"dropped": [],
			"retyped": [],
			"unique_changed": [],
			"default_changed": [],
			"made_strict": False,
		}

	live = _live_kinds(conn, database_table=database_table)
	live_unique = grovedb_connection_py_module.unique_columns(conn, database_table=database_table)
	desired = _desired_kinds(desired_cols)
	added = [c for c in desired if c not in live]
	dropped = [c for c in live if c not in desired]
	retyped = [c for c, kind in desired.items() if c in live and live[c] != kind]
	unique_changed = [
		c for c in desired if c in live and desired_cols[c]["unique"] != (c in live_unique)
	]
	live_defaults = _live_defaults(conn, database_table=database_table)
	default_changed = [
		c
		for c in desired
		if c in live and _default_sql(desired_cols[c]["default"]) != live_defaults[c]
	]
	made_strict = not _is_strict(conn, database_table=database_table)
	# SQLite can't ALTER in a UNIQUE column, so a new one rebuilds the
	# `@Database Table`.
	adds_unique = any(desired_cols[c]["unique"] for c in added)
	if dropped or retyped or unique_changed or default_changed or made_strict or adds_unique:
		status = "rebuilt"
	elif added:
		status = "altered"
	else:
		status = "unchanged"
	return {
		"status": status,
		"added": added,
		"dropped": dropped,
		"retyped": retyped,
		"unique_changed": unique_changed,
		"default_changed": default_changed,
		"made_strict": made_strict,
	}


def _plans(*, conn: sqlite3.Connection, desired: dict[str, dict]) -> dict[str, dict]:
	return {
		database_table: _plan_database_table(
			conn, database_table=database_table, desired_cols=desired_cols
		)
		for database_table, desired_cols in desired.items()
	}


def preview() -> dict:
	desired = grovedb_connection_py_module.collect_database_table_metadata()

	def preview_callback(*, conn: sqlite3.Connection) -> dict:
		plans = _plans(conn=conn, desired=desired)
		return {
			"database_tables": {
				database_table: plan for database_table, plan in plans.items() if plan["status"] != "unchanged"
			},
			"possible_renames": _possible_renames(conn, plans=plans, desired=desired),
		}

	return grovedb_connection_py_module.transaction(callback_function=preview_callback)


def pending() -> dict[str, dict]:
	return preview()["database_tables"]


def _undeclared_database_tables(conn: sqlite3.Connection, *, declared: dict) -> list[str]:
	cur = conn.execute(
		"SELECT name FROM sqlite_master "
		"WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
	)
	return [row[0] for row in cur.fetchall() if row[0] not in declared]


def _possible_renames(
	conn: sqlite3.Connection,
	*,
	plans: dict[str, dict],
	desired: dict[str, dict],
) -> list[dict]:
	# A renamed `@Concept` renames its `@Database Table`, so one about to be created with
	# exactly the columns of another, which no `@GroveDb Table` declares, is most likely
	# that one.
	undeclared = {
		database_table: (
			_live_kinds(conn, database_table=database_table),
			grovedb_connection_py_module.unique_columns(conn, database_table=database_table),
		)
		for database_table in _undeclared_database_tables(conn, declared=desired)
	}
	return [
		{"database_table": database_table, "renamed_from": old}
		for database_table, plan in plans.items()
		if plan["status"] == "created"
		for old, shape in undeclared.items()
		if shape == (
			_desired_kinds(desired[database_table]),
			{c for c, meta in desired[database_table].items() if meta["unique"]},
		)
	]


# ---------------------------------------------------------------------------
# Applying
# ---------------------------------------------------------------------------

def _create_ddl(database_table: str, *, desired_cols: dict[str, dict]) -> str:
	col_defs = "".join(
		f", {_column_def(col, meta=meta)}" for col, meta in desired_cols.items()
	)
	return (
		f"CREATE TABLE {grovedb_connection_py_module.quote_ident(database_table)} "
		f"(id INTEGER PRIMARY KEY AUTOINCREMENT{col_defs}) STRICT"
	)


def _rebuild(
	conn: sqlite3.Connection,
	*,
	database_table: str,
	desired_cols: dict[str, dict],
	live_cols: dict[str, str],
) -> None:
	# Copy-then-swap keeps every row; only dropped columns lose their values.
	staging = f"{database_table}__migrate"
	quoted_database_table = grovedb_connection_py_module.quote_ident(database_table)
	quoted_staging = grovedb_connection_py_module.quote_ident(staging)
	kept = ", ".join(
		grovedb_connection_py_module.quote_ident(c) for c in ["id", *desired_cols] if c == "id" or c in live_cols
	)
	seq = conn.execute(
		"SELECT seq FROM sqlite_sequence WHERE name = ?", (database_table,)
	).fetchone()

	conn.execute(_create_ddl(staging, desired_cols=desired_cols))
	try:
		conn.execute(
			f"INSERT INTO {quoted_staging} ({kept}) SELECT {kept} FROM {quoted_database_table}"
		)
	except sqlite3.IntegrityError as exc:
		raise ValueError(
			f"`@Database Table` '{database_table}' holds a value "
			f"its declared columns refuse ({exc}). "
			"Fix that row or the `@GroveDb Table`, then migrate again."
		) from exc
	conn.execute(f"DROP TABLE {quoted_database_table}")
	conn.execute(f"ALTER TABLE {quoted_staging} RENAME TO {quoted_database_table}")
	# Keeps ids of rows deleted before the rebuild from being given out again.
	if seq is not None:
		updated = conn.execute(
			"UPDATE sqlite_sequence SET seq = MAX(seq, ?) WHERE name = ?",
			(seq[0], database_table),
		).rowcount
		if updated == 0:
			conn.execute(
				"INSERT INTO sqlite_sequence (name, seq) VALUES (?, ?)",
				(database_table, seq[0]),
			)


def migrate() -> dict:
	if sqlite3.sqlite_version_info < _MIN_SQLITE:
		raise ValueError(
			f"LocalDb needs SQLite {'.'.join(map(str, _MIN_SQLITE))} or newer for "
			f"a STRICT `@Database Table`; this Python has {sqlite3.sqlite_version}."
		)
	desired = grovedb_connection_py_module.collect_database_table_metadata()

	def migrate_callback(*, conn: sqlite3.Connection) -> dict:
		plans = _plans(conn=conn, desired=desired)
		possible_renames = _possible_renames(conn, plans=plans, desired=desired)

		snapshot = None
		if any(plan["status"] == "rebuilt" for plan in plans.values()):
			snapshot = grovedb_data_backup_py_module.backup_data(
				reason="migrate",
			)["backup_path"]

		for database_table, plan in plans.items():
			desired_cols = desired[database_table]
			quoted_database_table = grovedb_connection_py_module.quote_ident(database_table)
			if plan["status"] == "created":
				conn.execute(_create_ddl(database_table, desired_cols=desired_cols))
			elif plan["status"] == "rebuilt":
				_rebuild(
					conn,
					database_table=database_table,
					desired_cols=desired_cols,
					live_cols=grovedb_connection_py_module.live_schema(conn, database_table=database_table),
				)
			elif plan["status"] == "altered":
				for col in plan["added"]:
					conn.execute(
						f"ALTER TABLE {quoted_database_table} ADD COLUMN "
						f"{_column_def(col, meta=desired_cols[col])}"
					)

		return {
			"database_tables": plans,
			"undeclared_database_tables": _undeclared_database_tables(conn, declared=desired),
			"possible_renames": possible_renames,
			"snapshot": snapshot,
		}

	return grovedb_connection_py_module.transaction(callback_function=migrate_callback)

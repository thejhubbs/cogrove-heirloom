import json
import re
import sqlite3
from pathlib import Path
from typing import Any, Callable

import py_bootstrap

import concept_py_module
import concept_reference_py_module
import mdai_file_py_module
import system_probe_py_module
import py_lib_py_module


# ---------------------------------------------------------------------------
# DB path
# ---------------------------------------------------------------------------

DEFAULT_DB_PATH: Path = (
	concept_py_module.Concept.parse("LocalDb Data").to_folder_path() / "localdb.db"
)

DEFAULT_GET_LIST_LIMIT = 100

# How long an operation waits for another process to let go of the database.
_BUSY_TIMEOUT_SECONDS = 5.0


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------

class RecordNotFoundError(ValueError):
	def __init__(self, *, database_table: str, id: int) -> None:
		super().__init__(f"`@Database Table` '{database_table}' has no row with id {id}.")


class DatabaseBusyError(ValueError):
	def __init__(self) -> None:
		super().__init__(
			"LocalDb is busy: another process held the database for more than "
			f"{_BUSY_TIMEOUT_SECONDS:g} seconds. Nothing was changed; try again."
		)


# ---------------------------------------------------------------------------
# Type mapping
# ---------------------------------------------------------------------------

_TYPE_MAP: dict[str, str] = {
	"string": "TEXT",
	"integer": "INTEGER",
	"real": "REAL",
	"bool": "INTEGER",
	"datetime": "TEXT",
}


def _sqlite_type(declared: str) -> str:
	t = declared.strip().lower()
	if t not in _TYPE_MAP:
		raise ValueError(
			f"Unknown column type '{declared}'. Supported: {sorted(_TYPE_MAP)}"
		)
	return _TYPE_MAP[t]


def _as_whole_number(column: str, *, raw: Any) -> int:
	if isinstance(raw, int) and not isinstance(raw, bool):
		return raw
	if isinstance(raw, float) and raw.is_integer():
		return int(raw)
	if isinstance(raw, str):
		try:
			return int(raw)
		except ValueError:
			pass
	raise ValueError(f"Column '{column}' expects a whole number, got {raw!r}.")


def _as_bool(column: str, *, raw: Any) -> int:
	if isinstance(raw, bool):
		return int(raw)
	if raw in (0, 1) and not isinstance(raw, float):
		return int(raw)
	if isinstance(raw, str) and raw.lower() in ("true", "false", "0", "1"):
		return 1 if raw.lower() in ("true", "1") else 0
	raise ValueError(f"Column '{column}' expects true or false, got {raw!r}.")


def coerce_value(column: str, *, declared_type: str, raw: Any) -> Any:
	if raw is None:
		return None
	if declared_type == "bool":
		return _as_bool(column, raw=raw)
	if declared_type == "integer":
		return _as_whole_number(column, raw=raw)
	if declared_type == "real":
		return float(raw)
	return raw if isinstance(raw, str) else json.dumps(raw)


# ---------------------------------------------------------------------------
# Name of a `@Database Table`
# ---------------------------------------------------------------------------

def _derive_database_table_name(mdai_body_section_title: str) -> str:
	clean = concept_reference_py_module.CONCEPT_REFERENCE_RE.sub(
		r"\1", mdai_body_section_title
	)
	clean = re.sub(r"\s+LocalDb\s+Table\s*$", "", clean, flags=re.IGNORECASE)
	clean = clean.strip()
	return py_lib_py_module.identifier_from_concept(clean)


# ---------------------------------------------------------------------------
# `@LocalDb Table` probing and schema collection
# ---------------------------------------------------------------------------

def _probe_localdb_table_paths() -> list[Path]:
	payload = system_probe_py_module.probe_system(
		facet=["localdb_table"],
	)
	paths: list[Path] = []
	for system_probe_record in payload["system_probe_records"]:
		if system_probe_record.get("structural_error"):
			continue
		paths.append(py_bootstrap.GROVE_FOLDER_ROOT / system_probe_record["path"])
	return paths


def collect_database_table_metadata() -> dict[str, dict[str, dict[str, Any]]]:
	localdb_table_paths = _probe_localdb_table_paths()
	database_table_meta: dict[str, dict[str, dict[str, Any]]] = {}
	file_by_database_table: dict[str, str] = {}

	for localdb_table_path in localdb_table_paths:
		document = mdai_file_py_module.MdaiFile.from_path(localdb_table_path)
		mdai_tables = list(document.mdai_tables)
		own_name = py_lib_py_module.identifier_from_concept(
			localdb_table_path.stem.removesuffix(" LocalDb Table")
		)
		if len(mdai_tables) != 1 or _derive_database_table_name(mdai_tables[0].mdai_heading) != own_name:
			raise ValueError(
				f"'{localdb_table_path}' must hold one `@Mdai Table` named for its own "
				f"`@Concept`, declaring `@Database Table` '{own_name}'."
			)
		for mdai_table in mdai_tables:
			database_table_name = _derive_database_table_name(mdai_table.mdai_heading)
			if database_table_name in database_table_meta:
				raise ValueError(
					f"Name collision: `@Database Table` '{database_table_name}' declared in both "
					f"'{file_by_database_table[database_table_name]}' and '{localdb_table_path}'"
				)
			col_meta: dict[str, dict[str, Any]] = {}
			for row in mdai_table.rows:
				if row.id.lower() == "id":
					raise ValueError(
						f"`@Database Table` '{database_table_name}' (file: {localdb_table_path}) "
						"declares 'id', which every `@Database Table` already has as its "
						"primary key."
					)
				type_cv = row.column("type")
				if type_cv is None or not type_cv.value:
					raise ValueError(
						f"Column '{row.id}' in `@Database Table` '{database_table_name}' "
						f"(file: {localdb_table_path}) has no 'type' declared."
					)
				declared = type_cv.value.strip().lower()
				default_cv = row.column("default")
				default = None
				if default_cv is not None and default_cv.value:
					try:
						default = coerce_value(
							row.id, declared_type=declared, raw=default_cv.value.strip()
						)
					except ValueError as exc:
						raise ValueError(
							f"`@Database Table` '{database_table_name}' "
							f"(file: {localdb_table_path}) declares a "
							f"default its column refuses. {exc}"
						) from exc
				unique_cv = row.column("unique")
				if unique_cv is not None and not unique_cv.is_boolean:
					raise ValueError(
						f"Column '{row.id}' in `@Database Table` '{database_table_name}' "
						f"(file: {localdb_table_path}) gives 'unique' a value; "
						"its presence alone marks the column unique."
					)
				col_meta[row.id] = {
					"sqlite_type": _sqlite_type(declared),
					"declared_type": declared,
					"default": default,
					"unique": unique_cv is not None,
				}
			database_table_meta[database_table_name] = col_meta
			file_by_database_table[database_table_name] = str(localdb_table_path)

	return database_table_meta


# ---------------------------------------------------------------------------
# Live schema read
# ---------------------------------------------------------------------------

def quote_ident(name: str) -> str:
	return '"' + name.replace('"', '""') + '"'


def database_table_exists(conn: sqlite3.Connection, *, database_table: str) -> bool:
	cur = conn.execute(
		"SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
		(database_table,),
	)
	return cur.fetchone() is not None


def checked_database_table(conn: sqlite3.Connection, *, database_table: str) -> str:
	# SQLite keeps bookkeeping of its own in the same file, in each `@Database Table`
	# whose name begins `sqlite_`, such as the counter that stops a deleted row's id
	# being reused.
	if database_table.lower().startswith("sqlite_"):
		raise ValueError(
			f"`@Database Table` '{database_table}' is SQLite's own, not one a "
			"`@LocalDb Table` declares."
		)
	if not database_table_exists(conn, database_table=database_table):
		raise ValueError(
			f"`@Database Table` '{database_table}' does not exist. A `@Database Table` newly "
			"declared by a `@LocalDb Table` appears once `pycli localdb_migrate_py_script` runs."
		)
	return quote_ident(database_table)


def checked_columns(
	conn: sqlite3.Connection,
	*,
	database_table: str,
	columns: list[str],
) -> list[str]:
	known = set(live_schema(conn, database_table=database_table)) | {"id"}
	unknown = [c for c in columns if c not in known]
	if unknown:
		raise ValueError(
			f"Unknown column(s) for `@Database Table` '{database_table}': "
			f"{', '.join(map(str, unknown))}. "
			f"Known: {', '.join(sorted(known))}"
		)
	return [quote_ident(c) for c in columns]


def _checked_object(value: Any, *, name: str) -> dict:
	# A `@Py Script` passes on whatever its JSON argument parsed to.
	if not isinstance(value, dict):
		raise ValueError(
			f"A {name} is an object of column names and their values, "
			f"not a {type(value).__name__}."
		)
	return value


def checked_row(
	conn: sqlite3.Connection,
	*,
	database_table: str,
	row_dict: dict,
	allow_id: bool = True,
) -> tuple[list[str], list]:
	_checked_object(row_dict, name="`@Database Table - Record`")
	if not allow_id and "id" in row_dict:
		raise ValueError(
			"A row's id is set when the row is inserted and never changes; "
			"leave 'id' out of the `@Database Table - Record`."
		)
	for column, value in row_dict.items():
		if value is not None and not isinstance(value, (str, int, float)):
			raise ValueError(
				f"Column '{column}' takes a single value, not a {type(value).__name__}."
			)
	columns = checked_columns(conn, database_table=database_table, columns=list(row_dict))
	return columns, list(row_dict.values())


def live_schema(conn: sqlite3.Connection, *, database_table: str) -> dict[str, str]:
	if not database_table_exists(conn, database_table=database_table):
		return {}
	cur = conn.execute(f"PRAGMA table_info({quote_ident(database_table)})")
	result: dict[str, str] = {}
	for row in cur.fetchall():
		col_name = row[1]
		col_type = row[2]
		if col_name == "id":
			continue
		result[col_name] = col_type
	return result


def unique_columns(conn: sqlite3.Connection, *, database_table: str) -> set[str]:
	unique: set[str] = set()
	for index in conn.execute(
		"SELECT name FROM pragma_index_list(?) WHERE \"unique\" = 1 AND origin = 'u'",
		(database_table,),
	).fetchall():
		columns = [
			row[0]
			for row in conn.execute("SELECT name FROM pragma_index_info(?)", (index[0],))
		]
		if len(columns) == 1:
			unique.add(columns[0])
	return unique


def database_table_row_count(conn: sqlite3.Connection, *, database_table: str) -> int:
	cur = conn.execute(
		f"SELECT COUNT(*) FROM {checked_database_table(conn, database_table=database_table)}"
	)
	return int(cur.fetchone()[0])


# ---------------------------------------------------------------------------
# Filter parsing
# ---------------------------------------------------------------------------

def filter_condition(
	conn: sqlite3.Connection,
	*,
	database_table: str,
	filter: dict | None,
	where_sql: str | None = None,
	where_params: list | None = None,
) -> tuple[str, list]:
	conditions: list[str] = []
	params: list = []
	if filter is not None:
		_checked_object(filter, name="filter")
	if filter:
		# IS, not =, so a None value matches a NULL column.
		columns = checked_columns(conn, database_table=database_table, columns=list(filter))
		conditions.extend(f"{col} IS ?" for col in columns)
		params.extend(filter.values())
	if where_sql is None:
		if where_params:
			raise ValueError("where_params has no where_sql to bind to.")
		return " AND ".join(conditions), params
	if not isinstance(where_sql, str) or not where_sql.strip():
		raise ValueError("where_sql takes a SQL expression as text.")
	if where_params is not None and not isinstance(where_params, list):
		raise ValueError("where_params takes a list of values.")
	# Trusted input: the expression is spliced in verbatim. sqlite3 itself
	# refuses a second statement.
	condition = f"({where_sql})"
	bound = list(where_params or [])
	try:
		# Compiled alone and run over no rows, so what SQLite refuses in the
		# expression is reported as the expression's fault.
		conn.execute(
			f"SELECT 1 FROM {checked_database_table(conn, database_table=database_table)} "
			f"WHERE {condition} LIMIT 0",
			bound,
		)
	except sqlite3.Error as exc:
		raise ValueError(f"SQLite refused where_sql: {exc}") from exc
	conditions.append(condition)
	params.extend(bound)
	return " AND ".join(conditions), params


# ---------------------------------------------------------------------------
# transaction
# ---------------------------------------------------------------------------

def _connect() -> sqlite3.Connection:
	db_path = Path(DEFAULT_DB_PATH)
	db_path.parent.mkdir(parents=True, exist_ok=True)
	# isolation_level=None gives transaction control to `transaction()`, whose
	# explicit BEGIN also covers schema statements.
	conn = sqlite3.connect(
		str(db_path), isolation_level=None, timeout=_BUSY_TIMEOUT_SECONDS
	)
	conn.row_factory = sqlite3.Row
	return conn


def _is_busy(exc: sqlite3.OperationalError) -> bool:
	# The low byte is the primary code; the rest says which kind of busy.
	code = getattr(exc, "sqlite_errorcode", None)
	return code is not None and code & 0xFF in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)


def transaction(
	*,
	callback_function: Callable[..., Any],
	callback_args: dict[str, Any] | None = None,
) -> Any:
	conn = _connect()
	try:
		# Every operation reads before it writes, and SQLite refuses a read
		# transaction's upgrade to a write outright when another writer holds
		# the lock. IMMEDIATE takes the write lock up front, where the busy
		# timeout waits the other writer out instead.
		try:
			conn.execute("BEGIN IMMEDIATE")
		except sqlite3.OperationalError as exc:
			if _is_busy(exc):
				raise DatabaseBusyError() from exc
			raise
		try:
			result = callback_function(conn=conn, **(callback_args or {}))
		except sqlite3.IntegrityError as exc:
			# A value its column's type refuses, or a broken CHECK or UNIQUE:
			# the caller's data is wrong, not the code.
			conn.rollback()
			raise ValueError(str(exc)) from exc
		except BaseException:
			conn.rollback()
			raise
		conn.commit()
		return result
	finally:
		conn.close()

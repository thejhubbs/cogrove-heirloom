from pathlib import Path
from typing import Any, Callable

import grovedb_connection_py_module
import grovedb_migrate_py_module


def is_new() -> bool:
	db_path = Path(grovedb_connection_py_module.DEFAULT_DB_PATH)
	# An empty file is what a failed first migrate leaves behind.
	return not db_path.exists() or db_path.stat().st_size == 0


def database(
	*,
	callback_function: Callable[..., Any],
	callback_args: dict[str, Any] | None = None,
) -> Any:
	if is_new():
		grovedb_migrate_py_module.migrate()
	return grovedb_connection_py_module.transaction(
		callback_function=callback_function,
		callback_args=callback_args,
	)


def problems() -> list[str]:
	# A new database differs from nothing: its first connection migrates it.
	if is_new():
		return []
	database_tables = ", ".join(
		f"`{database_table}`" for database_table in grovedb_migrate_py_module.pending()
	)
	if not database_tables:
		return []
	return [
		"`@LocalDb Lifecycle`: the live schema differs from the `@GroveDb Table` of "
		f"{database_tables}. "
		"`pycli grovedb_migrate_py_script` brings it in line, per `@Sync GroveDb Schema`."
	]

import sqlite3

import localdb_connection_py_module
import localdb_data_backup_py_module
from localdb_lifecycle_py_module import database


def rename_table(*, database_table: str, new_name: str) -> dict:
	if new_name == database_table:
		raise ValueError(f"`@Database Table` '{database_table}' already has that name.")
	# A rename follows the rename of a `@Concept`, so the new name is one a `@LocalDb Table`
	# already declares; anything else would be a `@Database Table` no schema owns.
	if new_name not in localdb_connection_py_module.collect_database_table_metadata():
		raise ValueError(
			f"No `@LocalDb Table` declares a `@Database Table` named '{new_name}'; "
			"nothing was renamed."
		)

	def rename_table_callback(
		*,
		conn: sqlite3.Connection,
		database_table: str,
		new_name: str,
	) -> dict:
		quoted_database_table = localdb_connection_py_module.checked_database_table(conn, database_table=database_table)
		# A migrate run after the rename of the `@Concept` has already made the new
		# `@Database Table`, empty; it gives way to the rows being moved.
		target_exists = localdb_connection_py_module.database_table_exists(conn, database_table=new_name)
		if target_exists and localdb_connection_py_module.database_table_row_count(conn, database_table=new_name) > 0:
			raise ValueError(
				f"`@Database Table` '{new_name}' already exists and has rows; "
				"nothing was renamed."
			)
		snapshot = localdb_data_backup_py_module.backup_data(
			reason="rename-table",
		)["backup_path"]
		if target_exists:
			conn.execute(f"DROP TABLE {localdb_connection_py_module.quote_ident(new_name)}")
		conn.execute(
			f"ALTER TABLE {quoted_database_table} RENAME TO {localdb_connection_py_module.quote_ident(new_name)}"
		)
		return {"status": "ok", "snapshot": snapshot}

	return database(
		callback_function=rename_table_callback,
		callback_args={
			"database_table": database_table,
			"new_name": new_name,
		},
	)

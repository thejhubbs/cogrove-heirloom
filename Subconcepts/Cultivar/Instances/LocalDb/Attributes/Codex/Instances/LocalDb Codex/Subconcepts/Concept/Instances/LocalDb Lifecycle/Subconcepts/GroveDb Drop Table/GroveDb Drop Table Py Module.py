import sqlite3

import grovedb_connection_py_module
import grovedb_data_backup_py_module
from localdb_lifecycle_py_module import database


def drop_table(*, database_table: str) -> dict:
	def drop_table_callback(*, conn: sqlite3.Connection, database_table: str) -> dict:
		quoted_database_table = grovedb_connection_py_module.checked_database_table(
			conn, database_table=database_table
		)
		snapshot = grovedb_data_backup_py_module.backup_data(
			reason="drop-table",
		)["backup_path"]
		conn.execute(f"DROP TABLE {quoted_database_table}")
		return {"status": "ok", "snapshot": snapshot}

	return database(
		callback_function=drop_table_callback,
		callback_args={
			"database_table": database_table,
		},
	)

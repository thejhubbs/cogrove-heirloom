import sqlite3

import localdb_connection_py_module
from localdb_lifecycle_py_module import database


def delete(*, database_table: str, id: int) -> None:
	def delete_callback(
		*,
		conn: sqlite3.Connection,
		database_table: str,
		id: int,
	) -> None:
		quoted_database_table = localdb_connection_py_module.checked_database_table(
			conn, database_table=database_table
		)
		cur = conn.execute(f"DELETE FROM {quoted_database_table} WHERE id = ?", (id,))
		if cur.rowcount == 0:
			raise localdb_connection_py_module.RecordNotFoundError(database_table=database_table, id=id)

	database(
		callback_function=delete_callback,
		callback_args={
			"database_table": database_table,
			"id": id,
		},
	)

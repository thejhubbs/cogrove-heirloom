import sqlite3

import localdb_connection_py_module
from localdb_lifecycle_py_module import database


def get_record(*, database_table: str, id: int) -> dict:
	def get_record_callback(
		*,
		conn: sqlite3.Connection,
		database_table: str,
		id: int,
	) -> dict:
		quoted_database_table = localdb_connection_py_module.checked_database_table(
			conn, database_table=database_table
		)
		cur = conn.execute(f"SELECT * FROM {quoted_database_table} WHERE id = ?", (id,))
		row = cur.fetchone()
		if row is None:
			raise localdb_connection_py_module.RecordNotFoundError(database_table=database_table, id=id)
		return dict(row)

	return database(
		callback_function=get_record_callback,
		callback_args={
			"database_table": database_table,
			"id": id,
		},
	)

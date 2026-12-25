import sqlite3

import grovedb_connection_py_module
from localdb_lifecycle_py_module import database


def update(*, database_table: str, id: int, row_dict: dict) -> None:
	def update_callback(
		*,
		conn: sqlite3.Connection,
		database_table: str,
		id: int,
		row_dict: dict,
	) -> None:
		if not row_dict:
			raise ValueError("Nothing to update: the `@Database Table - Record` has no columns.")
		quoted_database_table = grovedb_connection_py_module.checked_database_table(
			conn, database_table=database_table
		)
		columns, values = grovedb_connection_py_module.checked_row(
			conn, database_table=database_table, row_dict=row_dict, allow_id=False
		)
		assignments = ", ".join(f"{col} = ?" for col in columns)
		cur = conn.execute(
			f"UPDATE {quoted_database_table} SET {assignments} WHERE id = ?",
			[*values, id],
		)
		if cur.rowcount == 0:
			raise grovedb_connection_py_module.RecordNotFoundError(database_table=database_table, id=id)

	database(
		callback_function=update_callback,
		callback_args={
			"database_table": database_table,
			"id": id,
			"row_dict": row_dict,
		},
	)


def update_matching(*, database_table: str, filter: dict, row_dict: dict) -> int:
	if not filter:
		raise ValueError("update_matching needs a filter; an empty one would update every row.")
	if not row_dict:
		raise ValueError("Nothing to update: the `@Database Table - Record` has no columns.")

	def update_matching_callback(
		*,
		conn: sqlite3.Connection,
		database_table: str,
		filter: dict,
		row_dict: dict,
	) -> int:
		quoted_database_table = grovedb_connection_py_module.checked_database_table(
			conn, database_table=database_table
		)
		columns, values = grovedb_connection_py_module.checked_row(
			conn, database_table=database_table, row_dict=row_dict, allow_id=False
		)
		condition, params = grovedb_connection_py_module.filter_condition(
			conn, database_table=database_table, filter=filter
		)
		assignments = ", ".join(f"{col} = ?" for col in columns)
		return conn.execute(
			f"UPDATE {quoted_database_table} SET {assignments} WHERE {condition}",
			[*values, *params],
		).rowcount

	return database(
		callback_function=update_matching_callback,
		callback_args={
			"database_table": database_table,
			"filter": filter,
			"row_dict": row_dict,
		},
	)

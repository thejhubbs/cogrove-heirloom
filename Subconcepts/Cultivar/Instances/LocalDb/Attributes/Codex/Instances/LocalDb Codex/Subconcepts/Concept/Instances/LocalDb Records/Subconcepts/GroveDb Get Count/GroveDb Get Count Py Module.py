import sqlite3

import grovedb_connection_py_module
from grovedb_lifecycle_py_module import database


def get_count(
	*,
	database_table: str,
	filter: dict | None = None,
	where_sql: str | None = None,
	where_params: list | None = None,
) -> int:
	def get_count_callback(
		*,
		conn: sqlite3.Connection,
		database_table: str,
		filter: dict | None,
		where_sql: str | None,
		where_params: list | None,
	) -> int:
		quoted_database_table = grovedb_connection_py_module.checked_database_table(
			conn, database_table=database_table
		)
		condition, params = grovedb_connection_py_module.filter_condition(
			conn,
			database_table=database_table,
			filter=filter,
			where_sql=where_sql,
			where_params=where_params,
		)
		where_clause = f" WHERE {condition}" if condition else ""
		cur = conn.execute(
			f"SELECT COUNT(*) FROM {quoted_database_table}{where_clause}", params
		)
		return int(cur.fetchone()[0])

	return database(
		callback_function=get_count_callback,
		callback_args={
			"database_table": database_table,
			"filter": filter,
			"where_sql": where_sql,
			"where_params": where_params,
		},
	)

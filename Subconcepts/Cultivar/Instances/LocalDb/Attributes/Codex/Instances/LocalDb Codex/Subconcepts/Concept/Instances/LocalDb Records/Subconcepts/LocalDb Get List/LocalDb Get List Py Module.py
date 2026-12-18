import sqlite3

import localdb_connection_py_module
from localdb_lifecycle_py_module import database


def _get_list(
	*,
	conn: sqlite3.Connection,
	database_table: str,
	filter: dict | None = None,
	limit: int | None = None,
	offset: int | None = None,
	order_by: dict | None = None,
	where_sql: str | None = None,
	where_params: list | None = None,
) -> list[dict]:
	quoted_database_table = localdb_connection_py_module.checked_database_table(
		conn, database_table=database_table
	)
	condition, params = localdb_connection_py_module.filter_condition(
		conn,
		database_table=database_table,
		filter=filter,
		where_sql=where_sql,
		where_params=where_params,
	)
	where_clause = f" WHERE {condition}" if condition else ""
	if limit is None:
		row_limit = localdb_connection_py_module.DEFAULT_GET_LIST_LIMIT
	elif limit <= 0:
		row_limit = None
	else:
		row_limit = limit
	offset_clause = ""
	if offset is not None:
		if offset < 0:
			raise ValueError(f"offset must be 0 or more, got {offset}.")
		offset_clause = f" OFFSET {int(offset)}"
	# SQLite only takes OFFSET after a LIMIT; -1 is its "no limit".
	if row_limit is not None:
		limit_clause = f" LIMIT {int(row_limit)}"
	elif offset_clause:
		limit_clause = " LIMIT -1"
	else:
		limit_clause = ""
	order_clause = ""
	if order_by is not None:
		if not isinstance(order_by, dict):
			raise ValueError(
				'order_by is an object like {"column": "name", "direction": "ASC"}, '
				f"not a {type(order_by).__name__}."
			)
		column = order_by.get("column", "")
		direction = order_by.get("direction", "ASC")
		if not isinstance(column, str) or not isinstance(direction, str):
			raise ValueError("order_by takes its column and its direction as text.")
		column = column.strip()
		direction = direction.strip().upper()
		if not column:
			raise ValueError("order_by names no column.")
		if direction not in ("ASC", "DESC"):
			raise ValueError(
				f"Invalid order_by direction '{direction}'. "
				"Must be 'ASC' or 'DESC'."
			)
		(quoted_column,) = localdb_connection_py_module.checked_columns(
			conn, database_table=database_table, columns=[column]
		)
		order_clause = f" ORDER BY {quoted_column} {direction}"
	sql = (
		f"SELECT * FROM {quoted_database_table}{where_clause}{order_clause}"
		f"{limit_clause}{offset_clause}"
	)
	cur = conn.execute(sql, params)
	return [dict(row) for row in cur.fetchall()]


def get_list(
	*,
	database_table: str,
	filter: dict | None = None,
	limit: int | None = None,
	offset: int | None = None,
	order_by: dict | None = None,
	where_sql: str | None = None,
	where_params: list | None = None,
) -> list[dict]:
	return database(
		callback_function=_get_list,
		callback_args={
			"database_table": database_table,
			"filter": filter,
			"limit": limit,
			"offset": offset,
			"order_by": order_by,
			"where_sql": where_sql,
			"where_params": where_params,
		},
	)

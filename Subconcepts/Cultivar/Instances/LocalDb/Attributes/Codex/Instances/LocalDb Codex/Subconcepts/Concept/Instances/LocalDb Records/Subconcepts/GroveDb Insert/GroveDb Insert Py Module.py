import sqlite3

import grovedb_connection_py_module
from grovedb_lifecycle_py_module import database


def insert_row(*, conn: sqlite3.Connection, database_table: str, row_dict: dict) -> int:
	quoted_database_table = grovedb_connection_py_module.checked_database_table(
		conn, database_table=database_table
	)
	columns, values = grovedb_connection_py_module.checked_row(
		conn, database_table=database_table, row_dict=row_dict
	)
	if not columns:
		cur = conn.execute(f"INSERT INTO {quoted_database_table} DEFAULT VALUES")
		return cur.lastrowid
	placeholders = ", ".join("?" for _ in values)
	cur = conn.execute(
		f"INSERT INTO {quoted_database_table} ({', '.join(columns)}) "
		f"VALUES ({placeholders})",
		values,
	)
	return cur.lastrowid


def insert(*, database_table: str, row_dict: dict) -> int:
	return database(
		callback_function=insert_row,
		callback_args={
			"database_table": database_table,
			"row_dict": row_dict,
		},
	)

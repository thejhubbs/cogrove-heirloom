import sqlite3

import grovedb_connection_py_module
import grovedb_insert_py_module
from localdb_lifecycle_py_module import database


def upsert(
	*,
	database_table: str,
	key: str,
	row_dict: dict,
	filter: dict | None = None,
	where_sql: str | None = None,
	where_params: list | None = None,
) -> bool:
	def upsert_callback(
		*,
		conn: sqlite3.Connection,
		database_table: str,
		key: str,
		row_dict: dict,
		filter: dict | None,
		where_sql: str | None,
		where_params: list | None,
	) -> bool:
		quoted_database_table = grovedb_connection_py_module.checked_database_table(
			conn, database_table=database_table
		)
		# Keyed on id, the update writes the id the row already has.
		columns, values = grovedb_connection_py_module.checked_row(
			conn, database_table=database_table, row_dict=row_dict, allow_id=key == "id"
		)
		if row_dict.get(key) is None:
			raise ValueError(f"The `@Database Table - Record` needs a value for its key column '{key}'.")
		(quoted_key,) = grovedb_connection_py_module.checked_columns(
			conn, database_table=database_table, columns=[key]
		)
		if key != "id" and key not in grovedb_connection_py_module.unique_columns(
			conn, database_table=database_table
		):
			raise ValueError(
				f"Column '{key}' of `@Database Table` '{database_table}' is not unique. "
				"Mark it unique in its `@GroveDb Table`, "
				"then run `pycli grovedb_migrate_py_script`."
			)
		# The transaction holds the write lock from its start, so nothing can
		# insert the key between this check and the write.
		exists = conn.execute(
			f"SELECT 1 FROM {quoted_database_table} WHERE {quoted_key} = ?",
			(row_dict[key],),
		).fetchone()
		if exists is None:
			grovedb_insert_py_module.insert_row(
				conn=conn, database_table=database_table, row_dict=row_dict
			)
			return True

		condition, params = grovedb_connection_py_module.filter_condition(
			conn,
			database_table=database_table,
			filter=filter,
			where_sql=where_sql,
			where_params=where_params,
		)
		assignments = ", ".join(f"{col} = ?" for col in columns)
		where = f"{quoted_key} = ?" + (f" AND {condition}" if condition else "")
		return conn.execute(
			f"UPDATE {quoted_database_table} SET {assignments} WHERE {where}",
			[*values, row_dict[key], *params],
		).rowcount > 0

	return database(
		callback_function=upsert_callback,
		callback_args={
			"database_table": database_table,
			"key": key,
			"row_dict": row_dict,
			"filter": filter,
			"where_sql": where_sql,
			"where_params": where_params,
		},
	)

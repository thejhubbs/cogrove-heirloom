import uuid

import daysteward_event_py_module
import grovedb_get_list_py_module
import localdb_get_record_py_module
import localdb_insert_py_module


def insert_event(event: dict) -> dict:
	row = daysteward_event_py_module.stored_values(event)
	if row.get("key") is None:
		row["key"] = uuid.uuid4().hex
	row = daysteward_event_py_module.checked_event(row)
	if grovedb_get_list_py_module.get_list(
		database_table=daysteward_event_py_module.DATABASE_TABLE, filter={"key": row["key"]}
	):
		raise ValueError(f"An event already holds the key {row['key']!r}.")
	new_id = localdb_insert_py_module.insert(database_table=daysteward_event_py_module.DATABASE_TABLE, row_dict=row)
	return localdb_get_record_py_module.get_record(database_table=daysteward_event_py_module.DATABASE_TABLE, id=new_id)

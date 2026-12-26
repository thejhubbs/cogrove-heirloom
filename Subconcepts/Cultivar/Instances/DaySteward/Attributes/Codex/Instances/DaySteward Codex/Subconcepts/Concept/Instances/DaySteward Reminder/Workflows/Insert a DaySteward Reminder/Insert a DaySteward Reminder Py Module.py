from datetime import datetime

import daysteward_reminder_py_module
import grovedb_get_list_py_module
import grovedb_get_record_py_module
import grovedb_insert_py_module


def _now() -> datetime:
	return datetime.now()


def insert_reminder(reminder: dict) -> dict:
	row = daysteward_reminder_py_module.checked_reminder(reminder, now=_now())
	if row["event_key"] is not None:
		# The same reminder set twice for an event is one row, so it fires once.
		held = grovedb_get_list_py_module.get_list(
			database_table=daysteward_reminder_py_module.DATABASE_TABLE,
			filter={"event_key": row["event_key"], "fires_at": row["fires_at"], "fired_at": None},
		)
		if held:
			return held[0]
	new_id = grovedb_insert_py_module.insert(database_table=daysteward_reminder_py_module.DATABASE_TABLE, row_dict=row)
	return grovedb_get_record_py_module.get_record(
		database_table=daysteward_reminder_py_module.DATABASE_TABLE, id=new_id
	)

from datetime import datetime

import daysteward_reminder_py_module
import localdb_connection_py_module
import localdb_get_list_py_module
import localdb_get_record_py_module
import localdb_update_py_module


def _now() -> datetime:
	return datetime.now()


def _stored(id: int) -> dict:
	try:
		return localdb_get_record_py_module.get_record(database_table=daysteward_reminder_py_module.DATABASE_TABLE, id=id)
	except localdb_connection_py_module.RecordNotFoundError:
		raise ValueError(f"No reminder holds the id {id!r}.") from None


def update_reminder(id: int, *, changes: dict) -> dict:
	if not isinstance(changes, dict):
		raise ValueError(f"The changes come as an object keyed as a reminder is, not a {type(changes).__name__}.")
	if not changes:
		raise ValueError("Nothing to update: the changes are empty.")
	stored = _stored(id)
	if stored["fired_at"] is not None:
		raise ValueError(
			f"Reminder {id} fired at {stored['fired_at']}, and a reminder fires once. "
			"Set a new reminder through `@Insert a DaySteward Reminder`."
		)
	whole = {
		"event_key": stored["event_key"],
		"fires_at": stored["fires_at"],
		**daysteward_reminder_py_module.stored_alert(stored),
		**changes,
	}
	# A new time, in either form, takes the place of the one the reminder holds.
	if "minutes_before" in changes and "fires_at" not in changes:
		del whole["fires_at"]
	row = daysteward_reminder_py_module.checked_reminder(whole, now=_now())
	changed = {column: value for column, value in row.items() if value != stored[column]}
	if not changed:
		return stored
	if row["event_key"] is not None and changed.keys() & {"event_key", "fires_at"}:
		# The same reminder for an event is one row, so it fires once.
		held = localdb_get_list_py_module.get_list(
			database_table=daysteward_reminder_py_module.DATABASE_TABLE,
			filter={"event_key": row["event_key"], "fires_at": row["fires_at"], "fired_at": None},
		)
		if held:
			raise ValueError(
				f"Reminder {held[0]['id']} is already set for that event at {row['fires_at']}. "
				f"Keep that one, and remove reminder {id} through `@LocalDb Delete`."
			)
	# Written only while it is still to fire, so one that fires meanwhile stays as it fired.
	written = localdb_update_py_module.update_matching(
		database_table=daysteward_reminder_py_module.DATABASE_TABLE,
		filter={"id": stored["id"], "fired_at": None},
		row_dict=changed,
	)
	if not written:
		raise ValueError(f"Reminder {id} fired or was removed as the change reached it, so nothing was changed.")
	return localdb_get_record_py_module.get_record(
		database_table=daysteward_reminder_py_module.DATABASE_TABLE, id=stored["id"]
	)

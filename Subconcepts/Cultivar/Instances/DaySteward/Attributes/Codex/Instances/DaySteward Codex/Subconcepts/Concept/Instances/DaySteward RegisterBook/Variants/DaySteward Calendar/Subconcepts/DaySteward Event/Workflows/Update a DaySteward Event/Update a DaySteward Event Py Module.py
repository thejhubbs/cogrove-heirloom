from datetime import datetime

import daysteward_event_py_module
import daysteward_reminder_py_module
import grovedb_get_list_py_module
import localdb_get_record_py_module
import localdb_update_py_module

# What `@The User` answered for. A change to one of these asks them again.
_ANSWERED_FOR = ("starts_at", "ends_at", "all_day", "cancelled")


def _now() -> datetime:
	return datetime.now()


def _asked(changes: dict) -> dict:
	asked = daysteward_event_py_module.stored_values(changes)
	if not asked:
		raise ValueError("Nothing to update: the changes name no column.")
	return asked


def _update(stored: dict, *, asked: dict) -> dict:
	if asked.get("key", stored["key"]) != stored["key"]:
		raise ValueError("An event keeps its key.")
	asked = dict(asked)
	if asked.get("cancelled") and daysteward_event_py_module.has_ended(stored, now=_now()):
		del asked["cancelled"]
	# Checked with no answer first, so a cancellation is weighed before the
	# answer it resets.
	event = daysteward_event_py_module.checked_event({**stored, **asked, "attending": None})
	if "attending" in asked:
		event["attending"] = asked["attending"]
		# An answer settles what was unclear about the event, unless the change
		# says what still is.
		if asked["attending"] is not None and "trouble" not in asked:
			event["trouble"] = None
	elif all(event[column] == stored[column] for column in _ANSWERED_FOR):
		event["attending"] = stored["attending"]
	if event["cancelled"] and not stored["cancelled"]:
		event["batch"] = None
	event = daysteward_event_py_module.checked_event(event)
	changed = {
		column: value
		for column, value in event.items()
		if column not in stored or value != stored[column]
	}
	if changed:
		localdb_update_py_module.update(
			database_table=daysteward_event_py_module.DATABASE_TABLE, id=stored["id"], row_dict=changed
		)
	# An event's reminders were set for it as `@The User` approved it, so they
	# go once it is no longer Attending, or is moved.
	moved = any(event[column] != stored[column] for column in _ANSWERED_FOR)
	if stored["attending"] == 1 and (event["attending"] != 1 or moved):
		daysteward_reminder_py_module.remove_unfired(stored["key"])
	return localdb_get_record_py_module.get_record(
		database_table=daysteward_event_py_module.DATABASE_TABLE, id=stored["id"]
	)


def update_event(key: str, *, changes: dict) -> dict:
	asked = _asked(changes)
	rows = grovedb_get_list_py_module.get_list(
		database_table=daysteward_event_py_module.DATABASE_TABLE, filter={"key": key}
	)
	if not rows:
		raise ValueError(f"No event holds the key {key!r}.")
	return _update(rows[0], asked=asked)


def update_batch(batch: str, *, changes: dict) -> list[dict]:
	asked = _asked(changes)
	rows = grovedb_get_list_py_module.get_list(
		database_table=daysteward_event_py_module.DATABASE_TABLE,
		filter={"batch": batch, "attending": None},
		limit=0,
		order_by={"column": "starts_at"},
	)
	if not rows:
		raise ValueError(f"No Unapproved event carries the batch mark {batch!r}.")
	return [_update(row, asked=asked) for row in rows]

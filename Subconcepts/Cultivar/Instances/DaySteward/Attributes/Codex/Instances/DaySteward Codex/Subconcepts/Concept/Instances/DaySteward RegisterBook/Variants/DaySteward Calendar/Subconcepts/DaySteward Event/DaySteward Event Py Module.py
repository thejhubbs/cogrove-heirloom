import hashlib
from datetime import datetime, timedelta

import grovedb_connection_py_module

DATABASE_TABLE = "daysteward_event"

_TIME_COLUMNS = ("starts_at", "ends_at")
_BOOL_COLUMNS = ("all_day", "attending", "cancelled")
_MIDNIGHT = "T00:00:00"
# Short enough for an `@Agent` to name a key back, and wide enough that no two of
# the events of a `@Grove` share one.
_KEY_WIDTH = 16


def stored_time(column: str, *, raw: object) -> str:
	try:
		moment = datetime.fromisoformat(raw.strip()) if isinstance(raw, str) else None
	except ValueError:
		moment = None
	if moment is None:
		raise ValueError(
			f"`{column}` takes an ISO-8601 time as text, in the form YYYY-MM-DDTHH:MM:SS, got {raw!r}."
		)
	if moment.tzinfo is not None:
		# The calendar holds `@Machine - Time`, so a zoned time moves to it.
		moment = moment.astimezone().replace(tzinfo=None)
	return moment.isoformat(timespec="seconds")


def stored_values(values: dict) -> dict:
	if not isinstance(values, dict):
		raise ValueError(
			f"An event's values come as an object keyed by column, not a {type(values).__name__}."
		)
	stored = dict(values)
	for column in _TIME_COLUMNS:
		if stored.get(column) is not None:
			stored[column] = stored_time(column, raw=stored[column])
	for column in _BOOL_COLUMNS:
		if column in stored:
			stored[column] = grovedb_connection_py_module.coerce_value(
				column, declared_type="bool", raw=stored[column]
			)
	return stored


def checked_event(event: dict) -> dict:
	event = stored_values(event)
	for column in ("key", "title"):
		value = event.get(column)
		if not isinstance(value, str) or not value.strip():
			raise ValueError(f"An event needs a `{column}`.")
	starts_at = event.get("starts_at")
	if starts_at is None:
		raise ValueError("An event needs `starts_at`.")
	for column in ("all_day", "cancelled"):
		if event.get(column) is None:
			event[column] = 0
	if event.get("all_day"):
		if event.get("ends_at") is None:
			next_midnight = datetime.fromisoformat(starts_at) + timedelta(days=1)
			event["ends_at"] = next_midnight.isoformat(timespec="seconds")
		for column in _TIME_COLUMNS:
			if not event[column].endswith(_MIDNIGHT):
				raise ValueError(
					f"An all-day event takes a date for `{column}`, in the form YYYY-MM-DD, "
					f"got {event[column]}."
				)
	ends_at = event.get("ends_at")
	# A stored time is fixed-width text, so it sorts as the time it holds.
	if ends_at is not None and (ends_at < starts_at or (event.get("all_day") and ends_at == starts_at)):
		raise ValueError(
			f"The event would end at {ends_at}, before it starts at {starts_at}. "
			"Give `starts_at` and `ends_at` together."
		)
	if event.get("cancelled") and event.get("attending"):
		raise ValueError("A cancelled event is never Attending.")
	return event


def has_ended(event: dict, *, now: datetime) -> bool:
	return datetime.fromisoformat(event["ends_at"] or event["starts_at"]) <= now


def source_key(source: str, *, identity: str) -> str:
	for name, value in (("source", source), ("identity", identity)):
		if not isinstance(value, str) or not value.strip():
			raise ValueError(f"A key is made from a `{name}`.")
	return hashlib.sha256(f"{source}\n{identity}".encode()).hexdigest()[:_KEY_WIDTH]

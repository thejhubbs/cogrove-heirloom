import json
from datetime import datetime, timedelta

import daysteward_alert_py_module
import daysteward_event_py_module
import localdb_delete_py_module
import localdb_get_list_py_module

DATABASE_TABLE = "daysteward_reminder"

# The parts of an alert a reminder holds as JSON text.
_LINK_COLUMNS = ("opens", "buttons")
_TIME_KEYS = ("minutes_before", "fires_at")
_ALERT_KEYS = ("title", "body", "opens", "buttons")
# The parts of an alert a reminder of an event takes from the event where it holds none.
_EVENT_WORDS = ("title", "body")
_KEYS = ("event_key", *_TIME_KEYS, *_ALERT_KEYS)
_STANDING = {None: "Unapproved", 0: "Declined"}


def said_time(moment: datetime, *, beside: datetime) -> str:
	clock = f"at {moment:%H:%M}"
	# A time goes without its day where it falls on the day it is said on.
	if moment.date() == beside.date():
		return clock
	return f"{said_day(moment, beside=beside)}, {clock}"


def said_day(moment: datetime, *, beside: datetime) -> str:
	day = f"{moment:%A}, {moment:%B} {moment.day}"
	return day if moment.year == beside.year else f"{day}, {moment.year}"


def _named(names: tuple[str, ...] | list[str]) -> str:
	return ", ".join(f"`{name}`" for name in names)


def _event(key: object, *, now: datetime) -> dict:
	rows = (
		localdb_get_list_py_module.get_list(database_table=daysteward_event_py_module.DATABASE_TABLE, filter={"key": key})
		if isinstance(key, str)
		else []
	)
	if not rows:
		raise ValueError(f"No event holds the key {key!r}.")
	event = rows[0]
	if event["attending"] != 1:
		raise ValueError(
			f"Only an Attending event holds a reminder, and {event['title']!r} is "
			f"{_STANDING[event['attending']]}. Note the answer of `@The User` for it first."
		)
	if daysteward_event_py_module.has_ended(event, now=now):
		raise ValueError(f"{event['title']!r} has ended, so it takes no reminder.")
	return event


def _own_time(reminder: dict) -> str:
	if reminder.get("minutes_before") is not None:
		raise ValueError("`minutes_before` counts back from an event's start, so it comes with `event_key`.")
	if reminder.get("fires_at") is None:
		raise ValueError("A reminder with no event needs `fires_at`, the time it fires.")
	return daysteward_event_py_module.stored_time("fires_at", raw=reminder["fires_at"])


def _event_time(reminder: dict, *, event: dict) -> str:
	minutes = reminder.get("minutes_before")
	given = reminder.get("fires_at")
	if (minutes is None) == (given is None):
		raise ValueError(
			"A reminder of an event takes `minutes_before`, counted back from its start, "
			"or `fires_at`, a time of its own. Give one of the two."
		)
	if given is not None:
		fires_at = daysteward_event_py_module.stored_time("fires_at", raw=given)
		ends = event["ends_at"] or event["starts_at"]
		# A stored time is fixed-width text, so it sorts as the time it holds.
		if fires_at > ends:
			raise ValueError(
				f"The reminder would fire at {fires_at}, after {event['title']!r} ends at {ends}."
			)
		return fires_at
	if isinstance(minutes, bool) or not isinstance(minutes, int) or minutes < 0:
		raise ValueError(f"`minutes_before` takes a whole number of minutes, 0 or more, got {minutes!r}.")
	start = datetime.fromisoformat(event["starts_at"])
	return (start - timedelta(minutes=minutes)).isoformat(timespec="seconds")


def _said_start(event: dict, *, beside: datetime) -> str:
	start = datetime.fromisoformat(event["starts_at"])
	if event["all_day"]:
		day = "today" if start.date() == beside.date() else said_day(start, beside=beside)
		said = f"All day {day}."
	else:
		said = f"Starts {said_time(start, beside=beside)}."
	if event["location"]:
		# One line, so a place read at a source stays the alert's own text.
		said += f" Where: {' '.join(event['location'].split())}"
	return said


def event_alert(alert: dict, *, event: dict, beside: datetime) -> dict:
	return {
		**alert,
		"title": alert["title"] if alert.get("title") is not None else event["title"],
		"body": alert["body"] if alert.get("body") is not None else _said_start(event, beside=beside),
	}


def checked_reminder(reminder: dict, *, now: datetime) -> dict:
	if not isinstance(reminder, dict):
		raise ValueError(
			f"A reminder comes as an object of {_named(_KEYS)}, not a {type(reminder).__name__}."
		)
	unknown = sorted(set(reminder) - set(_KEYS))
	if unknown:
		raise ValueError(f"A reminder holds {_named(_KEYS)}, not {_named(unknown)}.")
	key = reminder.get("event_key")
	event = _event(key, now=now) if key is not None else None
	fires_at = _event_time(reminder, event=event) if event is not None else _own_time(reminder)
	given = {column: reminder.get(column) for column in _ALERT_KEYS}
	shown = given if event is None else event_alert(given, event=event, beside=datetime.fromisoformat(fires_at))
	# Checked whole as it would show, and stored with only the words it was given,
	# so a reminder of an event shows the event as it is when the reminder fires.
	alert = daysteward_alert_py_module.checked_alert(shown)
	for column in _EVENT_WORDS:
		if given[column] is None:
			alert[column] = None
	return {"fires_at": fires_at, **alert_columns(alert), "event_key": key}


def alert_columns(alert: dict) -> dict:
	return {
		"title": alert["title"],
		"body": alert["body"],
		"opens": json.dumps(alert["opens"]) if alert["opens"] else None,
		"buttons": json.dumps(alert["buttons"]) if alert["buttons"] else None,
	}


def stored_alert(reminder: dict) -> dict:
	alert = {"title": reminder["title"], "body": reminder["body"]}
	for column in _LINK_COLUMNS:
		held = reminder[column]
		try:
			alert[column] = json.loads(held) if held else None
		except ValueError:
			raise ValueError(f"`{column}` holds text that is not JSON: {held!r}.") from None
	return alert


def remove_unfired(event_key: str) -> int:
	unfired = localdb_get_list_py_module.get_list(
		database_table=DATABASE_TABLE, filter={"event_key": event_key, "fired_at": None}, limit=0
	)
	for reminder in unfired:
		localdb_delete_py_module.delete(database_table=DATABASE_TABLE, id=reminder["id"])
	return len(unfired)

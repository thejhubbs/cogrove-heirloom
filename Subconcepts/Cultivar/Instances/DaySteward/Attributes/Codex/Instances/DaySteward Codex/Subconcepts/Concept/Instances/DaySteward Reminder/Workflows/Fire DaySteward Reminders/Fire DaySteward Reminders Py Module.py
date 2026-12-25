from datetime import datetime, timedelta

import daysteward_alert_py_module
import daysteward_event_py_module
import daysteward_reminder_py_module
import grovedb_get_list_py_module
import grovedb_update_py_module

# A tick runs each minute, so a reminder fired later than this came due while none ran.
_LATE_AFTER = timedelta(minutes=1)
_EVENT_GONE = "Its event is no longer on the calendar."
_EVENT_NOT_ATTENDING = "Its event is no longer Attending."
_EVENT_ENDED = "It came due while no tick ran, and its event has ended."
_REMOVED = "It was fired or removed as this tick reached it."


def _now() -> datetime:
	return datetime.now()


def _event(reminder: dict) -> dict | None:
	if reminder["event_key"] is None:
		return None
	events = grovedb_get_list_py_module.get_list(
		database_table=daysteward_event_py_module.DATABASE_TABLE, filter={"key": reminder["event_key"]}
	)
	return events[0] if events else None


def _passed(reminder: dict, *, event: dict | None, late: bool, now: datetime) -> str | None:
	if reminder["event_key"] is None:
		return None
	if event is None:
		return _EVENT_GONE
	if event["attending"] != 1:
		return _EVENT_NOT_ATTENDING
	if late and daysteward_event_py_module.has_ended(event, now=now):
		return _EVENT_ENDED
	return None


def _shown(reminder: dict, *, event: dict | None, due: datetime, late: bool, now: datetime) -> dict:
	try:
		alert = daysteward_reminder_py_module.stored_alert(reminder)
		if event is not None:
			# Each word the reminder holds none of is the event's as it is now.
			alert = daysteward_reminder_py_module.event_alert(alert, event=event, beside=now)
		if late:
			was_due = f"Was due {daysteward_reminder_py_module.said_time(due, beside=now)}."
			alert["body"] = f"{alert['body']} {was_due}" if alert["body"] else was_due
		return daysteward_alert_py_module.fire_alert(alert)
	except ValueError as exc:
		return {"shown": False, "why": f"Its alert could not be read: {exc}"}


def _fired(reminder: dict, *, now: datetime) -> dict:
	due = datetime.fromisoformat(reminder["fires_at"])
	late = now - due > _LATE_AFTER
	event = _event(reminder)
	passed = _passed(reminder, event=event, late=late, now=now)
	said = {
		"id": reminder["id"],
		# The title its alert shows.
		"title": event["title"] if reminder["title"] is None and event is not None else reminder["title"],
		"fires_at": reminder["fires_at"],
		"event_key": reminder["event_key"],
	}
	# Marked before it shows, so one that fails to show is not shown again each
	# minute. The mark is a claim: where it changes no row, another tick or
	# `@The User` reached the reminder first.
	claimed = grovedb_update_py_module.update_matching(
		database_table=daysteward_reminder_py_module.DATABASE_TABLE,
		filter={"id": reminder["id"], "fired_at": None},
		row_dict={"fired_at": now.isoformat(timespec="seconds")},
	)
	if not claimed:
		return {**said, "shown": False, "why": _REMOVED}
	if passed is not None:
		return {**said, "shown": False, "why": passed}
	return {**said, **_shown(reminder, event=event, due=due, late=late, now=now)}


def fire_reminders() -> dict:
	now = _now()
	stamp = now.isoformat(timespec="seconds")
	unfired = grovedb_get_list_py_module.get_list(
		database_table=daysteward_reminder_py_module.DATABASE_TABLE,
		filter={"fired_at": None},
		limit=0,
		order_by={"column": "fires_at"},
	)
	# A stored time is fixed-width text, so it sorts as the time it holds.
	due = [reminder for reminder in unfired if reminder["fires_at"] <= stamp]
	reminders = [_fired(reminder, now=now) for reminder in due]
	return {
		"due": len(due),
		"shown": sum(reminder["shown"] for reminder in reminders),
		"reminders": reminders,
	}

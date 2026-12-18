import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import icalendar
import recurring_ical_events

import py_bootstrap

import daysteward_event_py_module
import daysteward_registerbook_source_py_module
import localdb_get_list_py_module

_CALENDAR_SCHEMES = ("webcal", "webcals")
# What marks an event of a feed as one of a repeating event's occurrences.
_REPEAT_PROPERTIES = ("RRULE", "RDATE", "RECURRENCE-ID")
_DAY = timedelta(days=1)


def _now() -> datetime:
	return datetime.now()


def _root() -> Path:
	return py_bootstrap.GROVE_FOLDER_ROOT


def _stamp(moment: datetime) -> str:
	return moment.isoformat(timespec="seconds")


def _address(record: dict) -> str:
	name = record["name"]
	address = daysteward_registerbook_source_py_module.written_address(daysteward_registerbook_source_py_module.mdai_body_section_text(record, mdai_body_section_title="Address"))
	if address is None:
		raise ValueError(
			f"{name} holds no `## Address`. The `@Artifact` of a feed names the address it is published at."
		)
	scheme, _, rest = address.partition("://")
	# A calendar address is an https address under another name.
	return f"https://{rest}" if scheme.lower() in _CALENDAR_SCHEMES else address


def _calendar(body: bytes, *, name: str) -> icalendar.Calendar:
	try:
		calendar = icalendar.Calendar.from_ical(body)
	except Exception:
		# The bytes come from outside, and whatever the parser raises on them
		# is the same finding.
		calendar = None
	if getattr(calendar, "name", None) != "VCALENDAR":
		raise ValueError(
			f"What the address of {name} answered is not a calendar feed. "
			"Check the address in its `@Artifact`."
		)
	return calendar


def _text(value: object) -> str | None:
	if isinstance(value, list):
		value = value[0] if value else None
	text = str(value).strip() if value is not None else ""
	return text or None


def _stored(value: date | datetime) -> str:
	if not isinstance(value, datetime):
		return f"{value.isoformat()}T00:00:00"
	if value.tzinfo is not None:
		# The calendar holds `@Machine - Time`, so a zoned time moves to it.
		value = value.astimezone().replace(tzinfo=None)
	return _stamp(value)


def _repeat_text(value: date | datetime) -> str:
	# One text for one instant, however the feed or this `@Machine` zones it, so
	# a key outlives a move between zones.
	if isinstance(value, datetime) and value.tzinfo is not None:
		return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
	return value.isoformat()


def _series(calendar: icalendar.Calendar) -> list[list]:
	by_uid: dict[str, list] = {}
	alone: list[list] = []
	for component in calendar.walk("VEVENT"):
		uid = _text(component.get("UID"))
		if uid is None:
			alone.append([component])
		else:
			by_uid.setdefault(uid, []).append(component)
	return [*by_uid.values(), *alone]


def _occurrences(series: list, *, start: datetime, end: datetime) -> list:
	holder = icalendar.Calendar()
	for component in series:
		holder.add_component(component)
	# A day wider on each side than the read, since the library weighs a zoned
	# time and a floating one differently against a bound. `_within` settles
	# each edge.
	return recurring_ical_events.of(holder).between(
		(start - _DAY).astimezone(), (end + _DAY).astimezone()
	)


def _key(occurrence: icalendar.Event, *, name: str, title: str, repeats: bool) -> str:
	uid = _text(occurrence.get("UID"))
	given = _repeat_text(occurrence.get("RECURRENCE-ID", occurrence["DTSTART"]).dt)
	if uid is None:
		identity = f"{title}\n{given}"
	elif repeats:
		# The time its repeat gives an occurrence, which a moved one keeps.
		identity = f"{uid}\n{given}"
	else:
		identity = uid
	return daysteward_event_py_module.source_key(name, identity=identity)


def _event(occurrence: icalendar.Event, *, name: str, repeats: bool) -> dict:
	title = _text(occurrence.get("SUMMARY")) or "Untitled"
	start = occurrence["DTSTART"].dt
	end = occurrence["DTEND"].dt if "DTEND" in occurrence else None
	all_day = not isinstance(start, datetime)
	starts_at = _stored(start)
	ends_at = _stored(end) if end is not None else None
	if not all_day and ends_at == starts_at:
		# The library ends an event with no end as it starts, which the
		# calendar holds as no end.
		ends_at = None
	cancelled = (_text(occurrence.get("STATUS")) or "").upper() == "CANCELLED"
	checked = daysteward_event_py_module.checked_event(
		{
			"key": _key(occurrence, name=name, title=title, repeats=repeats),
			"title": title,
			"starts_at": starts_at,
			"ends_at": ends_at,
			"all_day": all_day,
			"cancelled": cancelled,
		}
	)
	return {
		"key": checked["key"],
		"title": title,
		"starts_at": checked["starts_at"],
		"ends_at": checked["ends_at"],
		"all_day": all_day,
		"location": _text(occurrence.get("LOCATION")),
		"description": _text(occurrence.get("DESCRIPTION")),
		"cancelled": cancelled,
		"repeats": repeats,
	}


def _unreadable(component: icalendar.Event, *, why: str) -> dict:
	start = component.get("DTSTART")
	return {
		"title": _text(component.get("SUMMARY")) or "Untitled",
		"starts_at": _stored(start.dt) if start is not None else None,
		"why": why,
	}


def _within(event: dict, *, start: str, end: str) -> bool:
	# A stored time is fixed-width text, so it sorts as the time it holds.
	if event["starts_at"] >= end:
		return False
	if event["ends_at"] is None:
		return event["starts_at"] >= start
	return event["ends_at"] > start


def _read(
	calendar: icalendar.Calendar, *, name: str, start: datetime, end: datetime
) -> tuple[list[dict], list[dict]]:
	events: dict[str, dict] = {}
	unreadable: list[dict] = []
	for series in _series(calendar):
		unreadable += [
			_unreadable(component, why="It holds no start.")
			for component in series
			if "DTSTART" not in component
		]
		series = [component for component in series if "DTSTART" in component]
		if not series:
			continue
		repeats = any(mark in component for component in series for mark in _REPEAT_PROPERTIES)
		try:
			occurrences = _occurrences(series, start=start, end=end)
		except Exception as exc:
			# One event the library cannot expand is one unreadable event, and
			# the rest of the feed is still read.
			why = f"Its repeat could not be read: {' '.join(str(exc).split())}"
			unreadable.append(_unreadable(series[0], why=why))
			continue
		for occurrence in occurrences:
			try:
				event = _event(occurrence, name=name, repeats=repeats)
			except ValueError as exc:
				unreadable.append(_unreadable(occurrence, why=str(exc)))
				continue
			if not _within(event, start=_stamp(start), end=_stamp(end)):
				continue
			if event["key"] in events:
				why = "The feed names another event the same way, and that one is read."
				unreadable.append(_unreadable(occurrence, why=why))
				continue
			events[event["key"]] = event
	return (
		sorted(events.values(), key=lambda event: (event["starts_at"], event["title"])),
		sorted(unreadable, key=lambda event: (event["starts_at"] or "", event["title"])),
	)


def read_feed(source: str, *, days: int = 30) -> dict:
	if isinstance(days, bool) or not isinstance(days, int) or days < 1:
		raise ValueError(f"`days` takes a whole number of days, 1 or more, got {days!r}.")
	record = daysteward_registerbook_source_py_module.record(source)
	name = record["name"]
	now = _now()
	start = now.replace(hour=0, minute=0, second=0, microsecond=0)
	end = start + timedelta(days=days)
	body = daysteward_registerbook_source_py_module.fetch(_address(record), what=f"The feed of {name}")
	calendar = _calendar(body, name=name)
	events, unreadable = _read(calendar, name=name, start=start, end=end)
	held = {
		row["key"]
		for row in localdb_get_list_py_module.get_list(
			database_table=daysteward_event_py_module.DATABASE_TABLE, filter={"source": name}, limit=0
		)
	}
	for event in events:
		event["held"] = event["key"] in held
	read = {
		"source": name,
		"read_at": _stamp(now),
		"from": _stamp(start),
		"to": _stamp(end),
		"events": events,
		"unreadable": unreadable,
	}
	relative = daysteward_registerbook_source_py_module.read_file_path(record)
	path = _root() / relative
	path.parent.mkdir(parents=True, exist_ok=True)
	path.write_text(json.dumps(read, indent="\t", ensure_ascii=False) + "\n", encoding="utf-8")
	return {
		"file": relative,
		"source": name,
		"from": read["from"],
		"to": read["to"],
		"events": len(events),
		"held": sum(event["held"] for event in events),
		"unreadable": len(unreadable),
	}

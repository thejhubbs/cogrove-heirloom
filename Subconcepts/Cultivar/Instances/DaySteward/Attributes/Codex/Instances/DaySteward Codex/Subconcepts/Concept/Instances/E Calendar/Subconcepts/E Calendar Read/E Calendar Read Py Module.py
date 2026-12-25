from datetime import date, datetime, timedelta, timezone

import icalendar
import recurring_ical_events

# What marks an event of a feed as one of a repeating event's occurrences.
_REPEAT_PROPERTIES = ("RRULE", "RDATE", "RECURRENCE-ID")
_DAY = timedelta(days=1)


def _stamp(moment: datetime) -> str:
	return moment.isoformat(timespec="seconds")


def _calendar(body: bytes) -> icalendar.Calendar:
	try:
		calendar = icalendar.Calendar.from_ical(body)
	except Exception:
		# The bytes come from outside, and whatever the parser raises on them
		# is the same finding.
		calendar = None
	if getattr(calendar, "name", None) != "VCALENDAR":
		raise ValueError("The supplied bytes are not an iCalendar feed.")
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
	# an identity outlives a move between zones.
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


def _identity(occurrence: icalendar.Event, *, title: str, repeats: bool) -> str:
	uid = _text(occurrence.get("UID"))
	given = _repeat_text(occurrence.get("RECURRENCE-ID", occurrence["DTSTART"]).dt)
	if uid is None:
		return f"{title}\n{given}"
	if repeats:
		# A moved occurrence keeps the time it was originally given.
		return f"{uid}\n{given}"
	return uid


def _event(occurrence: icalendar.Event, *, repeats: bool) -> dict:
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
	if all_day and ends_at is None:
		ends_at = _stored(start + _DAY)
	if ends_at is not None and ends_at <= starts_at:
		raise ValueError("The occurrence has no positive duration.")
	return {
		"identity": _identity(occurrence, title=title, repeats=repeats),
		"title": title,
		"starts_at": starts_at,
		"ends_at": ends_at,
		"all_day": all_day,
		"location": _text(occurrence.get("LOCATION")),
		"description": _text(occurrence.get("DESCRIPTION")),
		"cancelled": cancelled,
		"repeats": repeats,
	}


def _date_value(prop: object) -> date | datetime | None:
	try:
		value = getattr(prop, "dt", None)
	except ValueError:
		# Missing, repeated or undecodable fields have no single date.
		return None
	if isinstance(value, datetime) and value.tzinfo is None and getattr(prop, "params", {}).get("TZID"):
		# A feed that names an unknown zone still gave the time a zone.
		return None
	return value if isinstance(value, date) else None


def _time_problem(component: icalendar.Event) -> str | None:
	# Expansion can normalize a bad end into a plausible event. Check the
	# supplied dates first, while the distinction is still available.
	if "DTSTART" not in component:
		return "It holds no start."
	start = _date_value(component["DTSTART"])
	if start is None:
		return "It holds no single readable start."
	if "RECURRENCE-ID" in component and _date_value(component["RECURRENCE-ID"]) is None:
		return "Its original occurrence time cannot be read."
	if "DURATION" in component:
		try:
			duration = getattr(component["DURATION"], "dt", None)
		except ValueError:
			duration = None
		if not isinstance(duration, timedelta) or duration < timedelta() or "DTEND" in component:
			return "Its duration is missing, negative or conflicts with its end."
	if "DTEND" in component:
		end = _date_value(component["DTEND"])
		if end is None or isinstance(start, datetime) != isinstance(end, datetime):
			return "Its end cannot be read in the same form as its start."
		if _stored(end) < _stored(start) or (not isinstance(start, datetime) and end == start):
			return "It ends too early for its start."
	return None


def _unreadable(component: icalendar.Event, *, why: str) -> dict:
	start = _date_value(component.get("DTSTART"))
	return {
		"title": _text(component.get("SUMMARY")) or "Untitled",
		"starts_at": _stored(start) if start is not None else None,
		"why": why,
	}


def _within(event: dict, *, start: str, end: str) -> bool:
	# A stored time is fixed-width text, so it sorts as the time it holds.
	if event["starts_at"] >= end:
		return False
	if event["ends_at"] is None:
		return event["starts_at"] >= start
	return event["ends_at"] > start


def read_icalendar(body: bytes, *, start: datetime, end: datetime) -> tuple[list[dict], list[dict]]:
	if start.tzinfo is not None or end.tzinfo is not None or start >= end:
		raise ValueError("Give an increasing span in the time zone of the machine running read_icalendar. Omit zone offsets.")
	calendar = _calendar(body)
	events: dict[str, dict] = {}
	unreadable: list[dict] = []
	for series in _series(calendar):
		problems = [
			_unreadable(component, why=why)
			for component in series
			if (why := _time_problem(component)) is not None
		]
		# Expanding a series without a broken exception could restore a
		# meeting at a time the owner has already moved or cancelled.
		if problems:
			unreadable.extend(problems)
			continue
		repeats = any(mark in component for component in series for mark in _REPEAT_PROPERTIES)
		try:
			occurrences = _occurrences(series, start=start, end=end)
		except Exception:
			# A library error may include the private bytes it was given.
			why = "Its repeat could not be read: check the recurrence rule and dates."
			unreadable.append(_unreadable(series[0], why=why))
			continue
		for occurrence in occurrences:
			try:
				event = _event(occurrence, repeats=repeats)
			except ValueError as exc:
				unreadable.append(_unreadable(occurrence, why=str(exc)))
				continue
			if not _within(event, start=_stamp(start), end=_stamp(end)):
				continue
			if event["identity"] in events:
				why = "The feed names another event the same way, and that one is read."
				unreadable.append(_unreadable(occurrence, why=why))
				continue
			events[event["identity"]] = event
	return (
		sorted(events.values(), key=lambda event: (event["starts_at"], event["title"])),
		sorted(unreadable, key=lambda event: (event["starts_at"] or "", event["title"])),
	)

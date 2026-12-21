import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import py_bootstrap

import artifact_history_py_module
import daysteward_connector_source_py_module
import daysteward_event_py_module
import daysteward_registerbook_source_py_module
import insert_a_daysteward_event_py_module
import localdb_get_list_py_module
import update_a_daysteward_event_py_module

_READ_KEYS = ("land", "events", "cancelled")
_LAND_KEYS = ("key", "batch", "trouble")
# What a read file holds of an event, by column of its `@Database Table`.
_FILE_COLUMNS = ("title", "starts_at", "ends_at", "all_day", "location", "cancelled")
# What an `@Agent` says of an event it read itself. The answer of `@The User` and the
# source are never a read's to give.
_AGENT_COLUMNS = ("key", "identity", *_FILE_COLUMNS, "batch", "trouble")
_TEXT_COLUMNS = ("title", "location", "batch", "trouble")


def _now() -> datetime:
	return datetime.now()


def _grove_folder_root() -> Path:
	return py_bootstrap.GROVE_FOLDER_ROOT


def _named(names: tuple[str, ...] | list[str]) -> str:
	return ", ".join(f"`{name}`" for name in names)


def _moment(text: object) -> datetime | None:
	try:
		moment = datetime.fromisoformat(text) if isinstance(text, str) else None
	except ValueError:
		return None
	if moment is not None and moment.tzinfo is not None:
		moment = moment.astimezone().replace(tzinfo=None)
	return moment


@dataclass
class _Plan:
	name: str
	# Each event the calendar holds from this source, by key.
	held: dict[str, dict]
	# Each key that belongs to an event another source or `@The User` made.
	taken: set[str]
	changes: dict[str, dict] = field(default_factory=dict)
	inserts: dict[str, dict] = field(default_factory=dict)

	def change(self, key: str, *, values: dict) -> None:
		self.changes.setdefault(key, {}).update(values)

	def place(self, key: str, *, values: dict, new: dict) -> None:
		if key in self.held:
			self.change(key, values=values)
		elif key in self.taken:
			raise ValueError(
				f"The key {key!r} belongs to an event {self.name} did not write, which a read leaves as it is."
			)
		else:
			# The same event written twice in one read is one row.
			self.inserts.setdefault(key, {"key": key, "source": self.name}).update(new)

	def held_key(self, key: object) -> str:
		if not isinstance(key, str) or key not in self.held:
			raise ValueError(
				f"No event from {self.name} holds the key {key!r}. "
				"A read names a key the calendar holds from its own source."
			)
		return key


def _calendar() -> list[dict]:
	return localdb_get_list_py_module.get_list(
		database_table=daysteward_event_py_module.DATABASE_TABLE, limit=0, order_by={"column": "starts_at"}
	)


def _list(read: dict, *, name: str) -> list:
	value = read.get(name)
	if value is None:
		return []
	if not isinstance(value, list):
		raise ValueError(f"`{name}` takes a list.")
	return value


def _checked_read(read: object) -> dict:
	if not isinstance(read, dict):
		raise ValueError(
			f"What a read decided comes as an object, not a {type(read).__name__}. "
			f"It holds any of {_named(_READ_KEYS)}."
		)
	unknown = sorted(set(read) - set(_READ_KEYS))
	if unknown:
		raise ValueError(f"A read holds {_named(_READ_KEYS)}, not {_named(unknown)}.")
	return read


def _read_file(record: dict, *, began: str) -> dict | None:
	name = record["name"]
	file = daysteward_registerbook_source_py_module.read_file_path(record)
	path = _grove_folder_root() / file
	if not path.exists():
		return None
	try:
		held = json.loads(path.read_text(encoding="utf-8"))
	except (OSError, ValueError):
		held = None
	if not isinstance(held, dict):
		held = {}
	events = held.get("events")
	times = {part: _moment(held.get(part)) for part in ("read_at", "from", "to")}
	keyed = isinstance(events, list) and all(
		isinstance(event, dict) and isinstance(event.get("key"), str) and event["key"].strip()
		for event in events
	)
	if not keyed or None in times.values() or not isinstance(held.get("source"), str):
		raise ValueError(f"{file!r} is not a read file. Read the source again with the `@Py Script` of its kind.")
	if held["source"] != name:
		raise ValueError(f"{file!r} holds what was read from {held['source']}, not from {name}.")
	# A file written before this read opened is what an earlier read saw.
	if times["read_at"] < datetime.fromisoformat(began):
		return None
	return {
		"from": times["from"],
		"to": times["to"],
		"complete": not held.get("unreadable"),
		"events": {
			event["key"]: {column: event[column] for column in _FILE_COLUMNS if column in event}
			for event in events
		},
	}


def _plan_file(plan: _Plan, *, file: dict, land: list, cancelled: list, now: datetime) -> None:
	events = file["events"]
	for key, values in events.items():
		if key in plan.held:
			plan.change(key, values=values)
	unknown: list[str] = []
	for item in land:
		if not isinstance(item, dict) or not isinstance(item.get("key"), str):
			raise ValueError("Each of `land` is an object that names a `key` of the read file.")
		extra = sorted(set(item) - set(_LAND_KEYS))
		if extra:
			raise ValueError(f"Each of `land` holds {_named(_LAND_KEYS)}, not {_named(extra)}.")
		key = item["key"]
		if key not in events:
			unknown.append(key)
			continue
		given = {column: item[column] for column in ("batch", "trouble") if column in item}
		plan.place(key, values=given, new={**events[key], **given})
	if unknown:
		raise ValueError(
			f"The read file holds no event keyed {', '.join(unknown)}. Name each key as the file gives it."
		)
	# An unreadable occurrence may be the missing one. Only explicit
	# cancellations can settle that case.
	if not file["complete"]:
		return
	# An event the source no longer lists, inside what was read of it, is cancelled.
	gone = [
		key
		for key, row in plan.held.items()
		if key not in events
		and not row["cancelled"]
		and not daysteward_event_py_module.has_ended(row, now=now)
		and file["from"] <= datetime.fromisoformat(row["starts_at"]) < file["to"]
	]
	# A source that answers with nothing at all, where events of it are still to
	# come, more likely failed than cancelled them all, and cancelling drops each
	# answer and reminder. The read names each one to cancel them all.
	if not events and set(gone) - set(cancelled):
		raise ValueError(
			f"{plan.name} read no events, where the calendar holds {len(gone)} of it still to come "
			"among the days read. Read it again later, or name each in `cancelled` if the source "
			"has truly emptied."
		)
	for key in gone:
		plan.change(key, values={"cancelled": True})


def _plan_events(plan: _Plan, *, events: list) -> None:
	for event in events:
		if not isinstance(event, dict):
			raise ValueError("Each of `events` is an object of an event's values by column.")
		extra = sorted(set(event) - set(_AGENT_COLUMNS))
		if extra:
			raise ValueError(
				f"A read gives an event's {_named(_AGENT_COLUMNS)}, not {_named(extra)}."
			)
		values = {column: value for column, value in event.items() if column not in ("key", "identity")}
		if "identity" in event:
			if event.get("key") is not None:
				raise ValueError("An event takes either a held `key` or a source `identity`.")
			if not isinstance(event["identity"], str) or not event["identity"].strip():
				raise ValueError("An event's `identity` must be nonempty text.")
		if event.get("key") is not None:
			plan.change(plan.held_key(event["key"]), values=values)
			continue
		whole = _checked(values, event={**values, "key": "new"})
		identity = event.get("identity", f"{whole['title']}\n{whole['starts_at']}")
		key = daysteward_event_py_module.source_key(plan.name, identity=identity)
		plan.place(key, values=values, new=values)


def _checked(values: dict, *, event: dict) -> dict:
	label = event.get("title") if isinstance(event.get("title"), str) else event.get("key")
	try:
		for column in _TEXT_COLUMNS:
			if values.get(column) is not None and not isinstance(values[column], str):
				raise ValueError(f"`{column}` takes text, got {values[column]!r}.")
		return daysteward_event_py_module.checked_event(event)
	except ValueError as exc:
		raise ValueError(f"The event {label!r} is refused. {exc}") from exc


def _plan(read: object, *, record: dict, now: datetime) -> _Plan:
	name = record["name"]
	began = daysteward_registerbook_source_py_module.sync_state(record)["read_began"]
	if began is None:
		raise ValueError(f"No read of {name} is open. A read is opened before it closes.")
	daysteward_connector_source_py_module.account(record)
	daysteward_registerbook_source_py_module.check_write(record)
	read = _checked_read(read)
	calendar = _calendar()
	plan = _Plan(
		name=name,
		held={row["key"]: row for row in calendar if row["source"] == name},
		taken={row["key"] for row in calendar if row["source"] != name},
	)
	# What the `@Py Script` of the source's kind read during this read is taken
	# in whatever the `@Agent` decided, so no event the source moved or dropped
	# stays as it was.
	file = _read_file(record, began=began)
	land = _list(read, name="land")
	cancelled = _list(read, name="cancelled")
	if file is not None:
		_plan_file(plan, file=file, land=land, cancelled=cancelled, now=now)
	elif land:
		raise ValueError(
			f"`land` names keys of a read file, and none of {name} was written during this read. "
			"Read the source again with the `@Py Script` of its kind."
		)
	_plan_events(plan, events=_list(read, name="events"))
	for key in cancelled:
		plan.change(plan.held_key(key), values={"cancelled": True})
	# Each write is checked before the first one lands, so a read that is
	# refused writes nothing.
	for event in plan.inserts.values():
		_checked(event, event=event)
	for key, values in plan.changes.items():
		_checked(values, event={**plan.held[key], **values, "attending": None})
	return plan


@artifact_history_py_module.one_snapshot()
def open_read(source: str) -> dict:
	commit = artifact_history_py_module.snapshot().commit
	record = daysteward_registerbook_source_py_module.record(source)
	account = daysteward_connector_source_py_module.account(record)
	now = _now()
	state = daysteward_registerbook_source_py_module.read_began(record, now=now)
	events = [
		row
		for row in _calendar()
		if row["source"] == record["name"] and not daysteward_event_py_module.has_ended(row, now=now)
	]
	return {
		"source": record["name"],
		"kind": record["kind"],
		"record": record["path"],
		"commit": commit,
		**({"account": account} if account is not None else {}),
		"sync_state": state,
		"events": events,
	}


@artifact_history_py_module.one_snapshot()
def check_read(source: str, *, read: dict) -> dict:
	record = daysteward_registerbook_source_py_module.record(source)
	_plan(read, record=record, now=_now())
	return {"source": record["name"]}


@artifact_history_py_module.one_snapshot()
def close_read(source: str, *, read: dict) -> dict:
	record = daysteward_registerbook_source_py_module.record(source)
	name = record["name"]
	plan = _plan(read, record=record, now=_now())
	counts = {"inserted": 0, "updated": 0, "cancelled": 0}
	for key, values in plan.changes.items():
		if not values:
			continue
		before = plan.held[key]
		after = update_a_daysteward_event_py_module.update_event(key, changes=values)
		if after["cancelled"] and not before["cancelled"]:
			counts["cancelled"] += 1
		elif after != before:
			counts["updated"] += 1
	for event in plan.inserts.values():
		insert_a_daysteward_event_py_module.insert_event(event)
		counts["inserted"] += 1
	return {"source": name, **counts, "sync_state": daysteward_registerbook_source_py_module.read_closed(record)}


@artifact_history_py_module.one_snapshot()
def fail_read(source: str, *, error: str) -> dict:
	record = daysteward_registerbook_source_py_module.record(source)
	state = daysteward_registerbook_source_py_module.read_failed(record, error=error, now=_now())
	return {"source": record["name"], "sync_state": state}

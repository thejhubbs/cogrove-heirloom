import json
from datetime import datetime, timedelta
from pathlib import Path

import py_bootstrap

import artifact_history_py_module
import daysteward_event_py_module
import daysteward_registerbook_source_py_module
import e_calendar_read_py_module
import localdb_get_list_py_module

_CALENDAR_SCHEMES = ("webcal", "webcals")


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


def _events(body: bytes, *, name: str, start: datetime, end: datetime) -> tuple[list[dict], list[dict]]:
	try:
		occurrences, unreadable = e_calendar_read_py_module.read_icalendar(body, start=start, end=end)
	except ValueError:
		raise ValueError(
			f"What the address of {name} answered is not a calendar feed. "
			"Check the address in its `@Artifact`."
		) from None
	events = []
	for occurrence in occurrences:
		key = daysteward_event_py_module.source_key(name, identity=occurrence.pop("identity"))
		try:
			daysteward_event_py_module.checked_event({"key": key, **occurrence})
		except ValueError as exc:
			unreadable.append({"title": occurrence["title"], "starts_at": occurrence["starts_at"], "why": str(exc)})
			continue
		events.append({"key": key, **occurrence})
	unreadable.sort(key=lambda event: (event["starts_at"] or "", event["title"]))
	return events, unreadable


@artifact_history_py_module.one_snapshot()
def read_feed(source: str, *, days: int = 30, commit: str | None = None) -> dict:
	if isinstance(days, bool) or not isinstance(days, int) or days < 1:
		raise ValueError(f"`days` takes a whole number of days, 1 or more, got {days!r}.")
	artifact_history_py_module.snapshot(commit=commit)
	record = daysteward_registerbook_source_py_module.record(source)
	name = record["name"]
	now = _now()
	start = now.replace(hour=0, minute=0, second=0, microsecond=0)
	end = start + timedelta(days=days)
	body = daysteward_registerbook_source_py_module.fetch(_address(record), what=f"The feed of {name}")
	events, unreadable = _events(body, name=name, start=start, end=end)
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

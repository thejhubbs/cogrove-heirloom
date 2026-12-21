import tempfile
from datetime import datetime, timedelta
from pathlib import Path

import py_bootstrap

import artifact_history_py_module
import concept_py_module
import daysteward_event_py_module
import daysteward_registerbook_source_py_module
import daysteward_reminder_py_module
import localdb_get_list_py_module
import py_lib_py_module
from mdai_file_py_module import MdaiError, MdaiFile

_ARTIFACT = "DaySteward Brief Artifact"
_MATTER = "DaySteward Correspondence Matter"
_SUMMARY = "Summary"
# A file that holds untrusted text carries the tag, as `@Untrusted Text - Provides a Tag Hook` says.
_TAG_HOOK = "`@Tag Hook`"
_UNTRUSTED_TEXT = "Untrusted Text"
_SUGGESTED = "Suggested User Actions"
_DRAFTS = ".cache/daysteward-brief"
_DAY = timedelta(days=1)
_WEEK = timedelta(days=7)
# The title of a reminder whose event was taken off the calendar after it fired.
_EVENT_GONE = "A reminder for an event no longer on the calendar"


def _now() -> datetime:
	return datetime.now()


def _root() -> Path:
	return py_bootstrap.GROVE_FOLDER_ROOT


def _brief_path() -> Path:
	return (
		concept_py_module.path_to_file("DaySteward Brief").parent
		/ py_lib_py_module.ARTIFACTS_COLLECTOR
		/ _ARTIFACT
		/ f"{_ARTIFACT}.mdai"
	)


def _destination() -> str:
	if py_lib_py_module.is_work_grove():
		raise ValueError("Build the Brief in the `@Grove - Primary`.")
	return _brief_path().relative_to(_root()).as_posix()


def _line(text: object) -> str:
	# One line, so no text from outside is read as an `@Mdai Heading` or a boundary.
	return " ".join(str(text).split())


def _day(moment: datetime, *, now: datetime) -> str:
	day = f"{moment:%A}, {moment:%B} {moment.day}"
	return day if moment.year == now.year else f"{day}, {moment.year}"


def _time(moment: datetime, *, now: datetime, beside: datetime | None = None) -> str:
	clock = f"{moment:%H:%M}"
	# A time goes without its day where it falls on the day it is listed beside.
	if beside is not None and moment.date() == beside.date():
		return clock
	return f"{_day(moment, now=now)}, {clock}"


def _when(event: dict, *, now: datetime, today: bool) -> str:
	start = datetime.fromisoformat(event["starts_at"])
	end = datetime.fromisoformat(event["ends_at"]) if event["ends_at"] else None
	opens_today = today and start.date() == now.date()
	if event["all_day"]:
		# An all-day event ends at the midnight that closes its last day.
		last = end - _DAY if end is not None else start
		if last.date() <= start.date():
			return "All day" if opens_today else f"{_day(start, now=now)}, all day"
		if opens_today:
			return f"All day, through {_day(last, now=now)}"
		return f"{_day(start, now=now)} through {_day(last, now=now)}, all day"
	when = _time(start, now=now, beside=now if today else None)
	if end is not None:
		when += f" to {_time(end, now=now, beside=start)}"
	return when


def _titled(event: dict, *, now: datetime, today: bool) -> str:
	return f"{_when(event, now=now, today=today)}: {_line(event['title'])}"


def _item(mdai_heading: str, *, level: int, facts: list[str]) -> list[str]:
	lines = [f"{'#' * level} {mdai_heading}", ""]
	for fact in facts:
		lines += [fact, ""]
	return lines


def _event_facts(event: dict, *, keyed: bool) -> list[str]:
	facts: list[str] = []
	if event["cancelled"]:
		facts.append("Cancelled at its source.")
	if event["location"]:
		facts.append(f"Where: {_line(event['location'])}")
	if event["source"]:
		facts.append(f"From: {_line(event['source'])}")
	if event["trouble"]:
		facts.append(f"Unclear: {_line(event['trouble'])}")
	if keyed:
		facts.append(f"Key: `{event['key']}`")
	return facts


def _listed(items: list[list[str]], *, none: str) -> list[str]:
	return [line for item in items for line in item] if items else [none, ""]


def _reminders(*, events: dict[str, dict], now: datetime) -> list[list[str]]:
	midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
	items: list[list[str]] = []
	for reminder in localdb_get_list_py_module.get_list(
		database_table=daysteward_reminder_py_module.DATABASE_TABLE, limit=0, order_by={"column": "fires_at"}
	):
		fires = datetime.fromisoformat(reminder["fires_at"])
		late = reminder["fired_at"] is None and fires < midnight
		if not late and not midnight <= fires < midnight + _DAY:
			continue
		words = {"title": reminder["title"], "body": reminder["body"]}
		event = events.get(reminder["event_key"])
		if event is not None:
			# Each word the reminder holds none of is its event's, as its alert shows it.
			shows = datetime.fromisoformat(reminder["fired_at"]) if reminder["fired_at"] else max(fires, now)
			words = daysteward_reminder_py_module.event_alert(words, event=event, beside=shows)
		facts: list[str] = []
		if words["body"]:
			facts.append(f"Says: {_line(words['body'])}")
		if late:
			facts.append("Due before today, and still to fire.")
		elif reminder["fired_at"] is not None:
			fired = datetime.fromisoformat(reminder["fired_at"])
			facts.append(f"Fired at {_time(fired, now=now, beside=now)}.")
		title = words["title"] if words["title"] is not None else _EVENT_GONE
		mdai_heading = f"{_time(fires, now=now, beside=now)}: {_line(title)}"
		items.append(_item(mdai_heading, level=3, facts=facts))
	return items


def _approvals(waiting: list[dict], *, now: datetime) -> list[list[str]]:
	# Events that share a batch mark are one item, since one answer covers them.
	groups: dict[tuple, list[dict]] = {}
	for event in waiting:
		mark = ("batch", event["batch"]) if event["batch"] else ("key", event["key"])
		groups.setdefault(mark, []).append(event)
	items: list[list[str]] = []
	for (kind, mark), events in groups.items():
		if kind == "key" or len(events) == 1:
			(event,) = events[:1]
			items.append(
				_item(
					_titled(event, now=now, today=False),
					level=4,
					facts=_event_facts(event, keyed=True),
				)
			)
			continue
		facts = [f"Batch: `{mark}`"]
		sources = {event["source"] for event in events}
		if len(sources) == 1 and events[0]["source"]:
			facts.append(f"From: {_line(events[0]['source'])}")
		members = []
		for event in events:
			member = f"- {_titled(event, now=now, today=False)}"
			if event["trouble"]:
				member += f" (unclear: {_line(event['trouble'])})"
			members.append(member)
		facts.append("\n".join(members))
		mdai_heading = f"{_line(mark)}: {len(events)} events, one answer"
		items.append(_item(mdai_heading, level=4, facts=facts))
	return items


def _uncommitted(path: str, *, snapshot: artifact_history_py_module.ArtifactSnapshot, staged: set[str]) -> bool:
	file = _root() / path
	try:
		data = file.read_bytes() if file.is_file() else None
	except OSError:
		return True
	return path in staged or data != snapshot.read_bytes(path)


def _sources(
	*, now: datetime, snapshot: artifact_history_py_module.ArtifactSnapshot, staged: set[str]
) -> tuple[list[list[str]], int, list[str]]:
	items: list[list[str]] = []
	failing = 0
	held: list[str] = []
	for record in daysteward_registerbook_source_py_module.records():
		attention = False
		try:
			state = daysteward_registerbook_source_py_module.sync_state(record)
			read = state["last_successful_read"]
			facts = [
				f"Last successful read: {_time(datetime.fromisoformat(read), now=now)}."
				if read
				else "Never read."
			]
			if state["last_error"]:
				failed = datetime.fromisoformat(state["last_error_at"])
				facts.append(f"Last error: {_time(failed, now=now)}: {_line(state['last_error'])}")
				attention = True
		except (MdaiError, OSError, ValueError):
			facts = ["Its `@Artifact` could not be read."]
			attention = True
		# Every sync leaves an uncommitted file to its author, so a forgotten
		# edit or a failed save would stop the reads without a word.
		if _uncommitted(record["path"], snapshot=snapshot, staged=staged):
			facts.append(
				"Its file holds an uncommitted change, so each sync leaves this source alone. "
				f"Commit `{record['path']}` with `@Commit a Writeset` and the next sync reads it again."
			)
			held.append(record["path"])
			attention = True
		if attention:
			failing += 1
		items.append(_item(_line(record["name"]), level=3, facts=facts))
	return items, failing, held


def _matters() -> list[list[str]]:
	names: list[str] = []
	for system_probe_record in artifact_history_py_module.records():
		if (
			system_probe_record["concept_kind"] != "artifact"
			or system_probe_record["facet"] != "spec"
			or system_probe_record["parent_concept"] != _MATTER
		):
			continue
		text = artifact_history_py_module.snapshot().read_text(system_probe_record["path"])
		if text is None:
			continue
		try:
			mdai_body_section = MdaiFile.from_text(text).get_mdai_heading(_SUGGESTED, required=False)
		except MdaiError:
			# A matter whose `@Mdai Body Section - Title` cannot be told apart still holds one, and
			# `@The User` is shown it.
			names.append(system_probe_record["concept"])
			continue
		if mdai_body_section is not None and mdai_body_section.mdai_heading_body.strip():
			names.append(system_probe_record["concept"])
	return [
		_item(name, level=4, facts=[f"Its suggestions wait in `@{name}`."])
		for name in sorted(names, key=str.casefold)
	]


def _shown(text: str) -> bool:
	# A Brief holds a Summary once its `@Agent` has written its parts, which is
	# when `@The User` is told of it.
	try:
		summary = MdaiFile.from_text(text).get_mdai_heading(_SUMMARY, required=False)
	except MdaiError:
		return True
	return summary is not None and bool(summary.mdai_heading_body.strip())


@artifact_history_py_module.one_snapshot()
def build_brief() -> dict:
	now = _now()
	path = _destination()
	# The build only reads. A draft of the Brief stops its save, which the
	# alert then names, so the lists are still built.
	snapshot = artifact_history_py_module.snapshot()
	staged = set(artifact_history_py_module.staged_paths())
	previous = snapshot.read_text(path)
	events = localdb_get_list_py_module.get_list(
		database_table=daysteward_event_py_module.DATABASE_TABLE, limit=0, order_by={"column": "starts_at"}
	)
	ahead = [event for event in events if not daysteward_event_py_module.has_ended(event, now=now)]
	tomorrow = (now + _DAY).replace(hour=0, minute=0, second=0, microsecond=0)
	today: list[list[str]] = []
	this_week: list[list[str]] = []
	for event in ahead:
		if not event["attending"]:
			continue
		starts = datetime.fromisoformat(event["starts_at"])
		if starts < tomorrow:
			today.append(
				_item(
					_titled(event, now=now, today=True),
					level=4,
					facts=_event_facts(event, keyed=False),
				)
			)
		elif starts < now + _WEEK:
			this_week.append(
				_item(
					_titled(event, now=now, today=False),
					level=4,
					facts=_event_facts(event, keyed=False),
				)
			)
	reminders = _reminders(events={event["key"]: event for event in events}, now=now)
	approvals = _approvals([event for event in ahead if event["attending"] is None], now=now)
	sources, failing, held = _sources(now=now, snapshot=snapshot, staged=staged)
	matters = _matters()
	mdai_body = [
		f"## {_TAG_HOOK}",
		"",
		f"### `@{_UNTRUSTED_TEXT}`",
		"",
		f"## {_SUMMARY}",
		"",
		"## Upcoming Reminders",
		"",
		*_listed(reminders, none="No reminder is set to fire today."),
		"## Upcoming Events",
		"",
		"### Today",
		"",
		*_listed(today, none="No event today."),
		"### This Week",
		"",
		*_listed(this_week, none="No event in the seven days ahead."),
		"## Sources",
		"",
		*_listed(sources, none="No source is set up."),
		f"## {_SUGGESTED}",
		"",
		"### Event Approval",
		"",
		*_listed(approvals, none="No event waits for an answer."),
		"### Correspondence Matters Updates",
		"",
		*_listed(matters, none="No matter holds a suggestion."),
	]
	built = f"Built {_day(now, now=now)}, {now.year}, {now:%H:%M}."
	doc = MdaiFile.create(mdai_file_title=_ARTIFACT, definition=built, no_lint=True)
	doc.set_mdai_body(mdai_body)
	# Each build keeps its own lists until the `@Agent` has completed the Brief.
	folder = _root() / _DRAFTS
	folder.mkdir(parents=True, exist_ok=True)
	with tempfile.NamedTemporaryFile(
		dir=folder, prefix=f"{snapshot.commit or 'empty'}.", suffix=".mdai", delete=False
	) as draft:
		draft.write(doc.render().encode("utf-8"))
	return {
		"brief": Path(draft.name).relative_to(_root()).as_posix(),
		"previous": path if previous and _shown(previous) else None,
		"commit": snapshot.commit,
		"reminders": len(reminders),
		"today": len(today),
		"this_week": len(this_week),
		"sources": len(sources),
		"failing_sources": failing,
		"approvals": len(approvals),
		"matters": len(matters),
		"uncommitted": ([path] if _uncommitted(path, snapshot=snapshot, staged=staged) else []) + held,
	}


def finish_brief(brief: str) -> dict:
	path = _destination()
	draft = _root() / brief
	if draft.is_symlink() or draft.parent != _root() / _DRAFTS or draft.suffix != ".mdai":
		raise ValueError("Give the draft path returned by the Brief build.")
	base = draft.name.partition(".")[0]
	snapshot = artifact_history_py_module.snapshot(commit=None if base == "empty" else base)
	if base == "empty" and snapshot.read_bytes(path) is not None:
		raise RuntimeError(f"Another build saved {path}. Build again from that version.")
	data = draft.read_bytes()
	doc = MdaiFile.from_text(data.decode("utf-8"))
	summary = doc.get_mdai_heading(_SUMMARY, required=False)
	if doc.mdai_file_title != _ARTIFACT or summary is None or not summary.mdai_heading_body.strip():
		raise ValueError("Finish the Brief with its Summary before saving it.")
	commit = artifact_history_py_module.save_changes(
		{path: data}, message="Build the DaySteward Brief", expected=snapshot
	)
	draft.unlink()
	return {"brief": path, "committed": commit}

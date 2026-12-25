import http.client
import json
import time
import urllib.error
import urllib.request
from datetime import datetime
from functools import cache

import pytest

import py_bootstrap

import artifact_history_py_module
import install_dependencies_py_module
import version_control_repository_py_module
import daysteward_event_py_module
import daysteward_feed_source_py_module
import daysteward_feed_source_py_script
import daysteward_registerbook_source_py_module
import insert_a_daysteward_event_py_module
import localdb_connection_py_module
import localdb_migrate_py_module

_HOST = "feeds.example.test"
_SECRET = "secret-token-9f3"
_ADDRESS = f"https://{_HOST}/calendar/{_SECRET}/basic.ics"
_NOW = datetime(2026, 11, 1, 9, 30, 0)

_STANDUP = """
	UID:standup-1
	SUMMARY:Standup
	DTSTART;TZID=America/New_York:20261102T090000
	DTEND;TZID=America/New_York:20261102T093000
	RRULE:FREQ=WEEKLY;COUNT=6
	EXDATE;TZID=America/New_York:20261116T090000
"""
_STANDUP_MOVED = """
	UID:standup-1
	RECURRENCE-ID;TZID=America/New_York:20261123T090000
	SUMMARY:Standup (moved)
	DTSTART;TZID=America/New_York:20261124T100000
	DTEND;TZID=America/New_York:20261124T103000
"""
_DENTIST = """
	UID:dentist-1
	SUMMARY:Dentist
	DTSTART:20261110T150000
	DTEND:20261110T160000
"""


@cache
def _event_schema() -> dict[str, dict]:
	return localdb_connection_py_module.collect_database_table_metadata()[daysteward_event_py_module.DATABASE_TABLE]


@pytest.fixture(autouse=True)
def db(tmp_path, monkeypatch):
	schema = _event_schema()
	monkeypatch.setattr(localdb_connection_py_module, "DEFAULT_DB_PATH", tmp_path / "localdb.db")
	monkeypatch.setattr(
		localdb_connection_py_module, "collect_database_table_metadata", lambda: {daysteward_event_py_module.DATABASE_TABLE: schema}
	)
	localdb_migrate_py_module.migrate()


def _path(name: str) -> str:
	return f"{py_bootstrap.CULTIVAR_INSTANCES}/DaySteward/Artifacts/{name}/{name}.mdai"


def _kept(folder, *, name: str, address: str | None) -> None:
	held = f"\n---\n\n## Address\n\n{address}\n" if address is not None else ""
	path = folder / _path(name)
	path.parent.mkdir(parents=True, exist_ok=True)
	path.write_text(f"# {name}\n{held}", encoding="utf-8")
	artifact_history_py_module.commit_paths([_path(name)], message="Set the feed address")


def _record(name: str) -> dict:
	if _path(name) not in artifact_history_py_module.snapshot().paths():
		raise ValueError(f"No source is named {name!r}.")
	return {"name": name, "kind": "DaySteward Feed Source", "path": _path(name)}


@pytest.fixture(autouse=True)
def grove(tmp_path, monkeypatch, installed_packages):
	version_control_repository_py_module.start_repository("dev", root=tmp_path)
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", tmp_path)
	monkeypatch.setattr(daysteward_feed_source_py_module, "_root", lambda: tmp_path)
	monkeypatch.setattr(daysteward_feed_source_py_module, "_now", lambda: _NOW)
	monkeypatch.setattr(daysteward_registerbook_source_py_module, "record", lambda source: _record(source))
	_kept(tmp_path, name="Team Calendar", address=_ADDRESS)
	return tmp_path


@pytest.fixture
def five_hours_behind_utc(monkeypatch):
	monkeypatch.setenv("TZ", "EST5")
	time.tzset()
	yield
	monkeypatch.undo()
	time.tzset()


def _calendar(*events: str) -> bytes:
	lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//test//test//EN"]
	for event in events:
		lines += ["BEGIN:VEVENT", *(line.strip() for line in event.strip().splitlines()), "END:VEVENT"]
	lines.append("END:VCALENDAR")
	return "\r\n".join(lines).encode() + b"\r\n"


@pytest.fixture
def serve(monkeypatch):
	def _serve(*events: str, body: bytes | None = None) -> list[str]:
		asked: list[str] = []
		answer = _calendar(*events) if body is None else body

		def _fetch(address: str) -> bytes:
			asked.append(address)
			return answer

		monkeypatch.setattr(daysteward_registerbook_source_py_module, "_fetch", _fetch)
		return asked

	return _serve


@pytest.fixture
def read(grove):
	def _read(source: str = "Team Calendar", **arguments) -> dict:
		result = daysteward_feed_source_py_module.read_feed(source, **arguments)
		return json.loads((grove / result["file"]).read_text(encoding="utf-8"))

	return _read


def _titles(listed: list[dict]) -> list[str]:
	return [event["title"] for event in listed]


def _keys(listed: list[dict]) -> list[str]:
	return [event["key"] for event in listed]


def test_a_weekly_repeat_is_read_as_each_occurrence_it_gives(serve, read, five_hours_behind_utc) -> None:
	serve(_STANDUP, _STANDUP_MOVED)
	events = read()["events"]
	assert [(event["title"], event["starts_at"], event["ends_at"]) for event in events] == [
		("Standup", "2026-11-02T09:00:00", "2026-11-02T09:30:00"),
		("Standup", "2026-11-09T09:00:00", "2026-11-09T09:30:00"),
		("Standup (moved)", "2026-11-24T10:00:00", "2026-11-24T10:30:00"),
		("Standup", "2026-11-30T09:00:00", "2026-11-30T09:30:00"),
	]
	assert all(event["repeats"] for event in events)
	assert len(set(_keys(events))) == 4


def test_a_moved_occurrence_keeps_the_key_its_repeat_gives_it(serve, read) -> None:
	serve(_STANDUP)
	as_given = read()["events"][2]
	serve(_STANDUP, _STANDUP_MOVED)
	moved = read()["events"][2]
	assert (as_given["title"], moved["title"]) == ("Standup", "Standup (moved)")
	assert as_given["starts_at"] != moved["starts_at"]
	assert as_given["key"] == moved["key"]
	assert moved["key"] == daysteward_event_py_module.source_key(
		"Team Calendar", identity="standup-1\n2026-11-23T14:00:00Z"
	)


def test_a_key_is_the_same_at_every_read_and_differs_by_source(serve, read, grove) -> None:
	serve(_STANDUP, _DENTIST)
	_kept(grove, name="Town Pool", address=_ADDRESS)
	first = _keys(read()["events"])
	assert first == _keys(read()["events"])
	assert not set(first) & set(_keys(read("Town Pool")["events"]))


def test_an_event_that_is_rescheduled_keeps_its_key(serve, read) -> None:
	serve(_DENTIST)
	(before,) = read()["events"]
	serve(_DENTIST.replace("20261110T15", "20261112T09").replace("20261110T16", "20261112T10"))
	(after,) = read()["events"]
	assert (before["starts_at"], after["starts_at"]) == ("2026-11-10T15:00:00", "2026-11-12T09:00:00")
	assert before["key"] == after["key"] == daysteward_event_py_module.source_key("Team Calendar", identity="dentist-1")
	assert after["repeats"] is False


def test_an_event_with_no_uid_is_keyed_by_its_title_and_its_start(serve, read) -> None:
	serve("SUMMARY:Open Swim\nDTSTART:20261110T120000\nRRULE:FREQ=WEEKLY;COUNT=2")
	events = read()["events"]
	assert _keys(events) == [
		daysteward_event_py_module.source_key("Team Calendar", identity="Open Swim\n2026-11-10T12:00:00"),
		daysteward_event_py_module.source_key("Team Calendar", identity="Open Swim\n2026-11-17T12:00:00"),
	]


def test_two_events_the_feed_names_the_same_way_are_read_as_one(serve, read) -> None:
	swim = "SUMMARY:Open Swim\nDTSTART:20261110T120000"
	serve(swim, swim)
	held = read()
	assert _titles(held["events"]) == ["Open Swim"]
	assert [event["why"] for event in held["unreadable"]] == [
		"The feed names another event the same way, and that one is read."
	]


def test_a_zoned_time_moves_to_machine_local_time_and_a_floating_one_stays(
	serve, read, five_hours_behind_utc
) -> None:
	serve(
		"UID:a\nSUMMARY:In UTC\nDTSTART:20261110T150000Z\nDTEND:20261110T160000Z",
		"UID:b\nSUMMARY:In Berlin\nDTSTART;TZID=Europe/Berlin:20261110T180000\nDTEND;TZID=Europe/Berlin:20261110T190000",
		"UID:c\nSUMMARY:Floating\nDTSTART:20261110T200000\nDTEND:20261110T210000",
	)
	assert [(event["title"], event["starts_at"], event["ends_at"]) for event in read()["events"]] == [
		("In UTC", "2026-11-10T10:00:00", "2026-11-10T11:00:00"),
		("In Berlin", "2026-11-10T12:00:00", "2026-11-10T13:00:00"),
		("Floating", "2026-11-10T20:00:00", "2026-11-10T21:00:00"),
	]


def test_an_event_of_a_date_is_all_day_and_ends_at_the_midnight_closing_its_last_day(serve, read) -> None:
	serve(
		"UID:a\nSUMMARY:Holiday\nDTSTART;VALUE=DATE:20261111",
		"UID:b\nSUMMARY:Fair\nDTSTART;VALUE=DATE:20261112\nDTEND;VALUE=DATE:20261113",
		"UID:c\nSUMMARY:Trip\nDTSTART;VALUE=DATE:20261114\nDTEND;VALUE=DATE:20261117",
	)
	events = read()["events"]
	assert [(event["title"], event["starts_at"], event["ends_at"]) for event in events] == [
		("Holiday", "2026-11-11T00:00:00", "2026-11-12T00:00:00"),
		("Fair", "2026-11-12T00:00:00", "2026-11-13T00:00:00"),
		("Trip", "2026-11-14T00:00:00", "2026-11-17T00:00:00"),
	]
	assert all(event["all_day"] is True for event in events)


def test_a_duration_gives_an_end_and_an_event_the_feed_gives_no_end_has_none(serve, read) -> None:
	serve(
		"UID:a\nSUMMARY:Call\nDTSTART:20261110T150000\nDURATION:PT1H30M",
		"UID:b\nSUMMARY:Deadline\nDTSTART:20261111T170000",
	)
	events = read()["events"]
	assert [(event["starts_at"], event["ends_at"]) for event in events] == [
		("2026-11-10T15:00:00", "2026-11-10T16:30:00"),
		("2026-11-11T17:00:00", None),
	]
	assert all(event["all_day"] is False for event in events)


def test_an_event_the_feed_cancels_is_read_as_cancelled(serve, read) -> None:
	serve(_DENTIST + "STATUS:CANCELLED", "UID:b\nSUMMARY:Call\nDTSTART:20261111T170000\nSTATUS:CONFIRMED")
	assert [(event["title"], event["cancelled"]) for event in read()["events"]] == [
		("Dentist", True),
		("Call", False),
	]


def test_text_the_feed_leaves_out_is_null_and_an_event_with_no_title_is_untitled(serve, read) -> None:
	serve(
		"UID:a\nDTSTART:20261110T150000",
		"UID:b\nSUMMARY:Call\nDTSTART:20261111T170000\nLOCATION: Room 4 \nDESCRIPTION:Bring the plan.",
	)
	bare, whole = read()["events"]
	assert (bare["title"], bare["location"], bare["description"]) == ("Untitled", None, None)
	assert (whole["location"], whole["description"]) == ("Room 4", "Bring the plan.")


def test_a_read_spans_today_and_the_days_asked_for(serve, read) -> None:
	serve(
		"UID:a\nSUMMARY:Yesterday\nDTSTART:20261031T100000\nDTEND:20261031T110000",
		"UID:b\nSUMMARY:Ended at midnight\nDTSTART:20261031T220000\nDTEND:20261101T000000",
		"UID:c\nSUMMARY:Still running\nDTSTART:20261031T220000\nDTEND:20261101T010000",
		"UID:d\nSUMMARY:Earlier today\nDTSTART:20261101T080000",
		"UID:e\nSUMMARY:Last hour\nDTSTART:20261107T230000\nDTEND:20261108T010000",
		"UID:f\nSUMMARY:At the end\nDTSTART:20261108T000000",
		"UID:g\nSUMMARY:Day before\nDTSTART;VALUE=DATE:20261031",
		"UID:h\nSUMMARY:Last day\nDTSTART;VALUE=DATE:20261107",
		"UID:i\nSUMMARY:Day after\nDTSTART;VALUE=DATE:20261108",
	)
	held = read(days=7)
	assert (held["from"], held["to"]) == ("2026-11-01T00:00:00", "2026-11-08T00:00:00")
	assert _titles(held["events"]) == ["Still running", "Earlier today", "Last day", "Last hour"]


def test_a_zoned_event_is_weighed_against_the_span_in_machine_local_time(
	serve, read, five_hours_behind_utc
) -> None:
	serve(
		"UID:a\nSUMMARY:Last night\nDTSTART:20261101T030000Z\nDTEND:20261101T040000Z",
		"UID:b\nSUMMARY:This morning\nDTSTART:20261101T050000Z\nDTEND:20261101T060000Z",
		"UID:c\nSUMMARY:Tomorrow night\nDTSTART:20261102T043000Z\nDTEND:20261102T053000Z",
		"UID:d\nSUMMARY:Next day\nDTSTART:20261102T050000Z\nDTEND:20261102T060000Z",
	)
	assert _titles(read(days=1)["events"]) == ["This morning", "Tomorrow night"]


def test_an_occurrence_the_calendar_holds_from_the_source_is_marked_held(serve, read) -> None:
	serve(_DENTIST, "UID:b\nSUMMARY:Call\nDTSTART:20261111T170000")
	dentist, call = read()["events"]
	assert (dentist["held"], call["held"]) == (False, False)
	insert_a_daysteward_event_py_module.insert_event(
		{"key": dentist["key"], "title": "Dentist", "starts_at": "2026-11-10T15:00:00", "source": "Team Calendar"}
	)
	insert_a_daysteward_event_py_module.insert_event(
		{"key": "elsewhere", "title": "Call", "starts_at": "2026-11-11T17:00:00", "source": "Town Pool"}
	)
	result = daysteward_feed_source_py_module.read_feed("Team Calendar")
	assert (result["events"], result["held"]) == (2, 1)
	dentist, call = read()["events"]
	assert (dentist["held"], call["held"]) == (True, False)


def test_an_event_that_cannot_be_read_is_set_aside_and_the_rest_is_read(serve, read) -> None:
	serve(
		_DENTIST,
		"UID:a\nSUMMARY:No start",
		"UID:b\nSUMMARY:Bad repeat\nDTSTART:20261113T150000\nRRULE:FREQ=NEVER",
	)
	held = read()
	assert _titles(held["events"]) == ["Dentist"]
	no_start, bad_repeat = held["unreadable"]
	assert no_start == {"title": "No start", "starts_at": None, "why": "It holds no start."}
	assert (bad_repeat["title"], bad_repeat["starts_at"]) == ("Bad repeat", "2026-11-13T15:00:00")
	assert bad_repeat["why"].startswith("Its repeat could not be read:")
	assert daysteward_feed_source_py_module.read_feed("Team Calendar")["unreadable"] == 2


def test_an_occurrence_a_rule_of_the_event_refuses_is_set_aside(serve, read, monkeypatch) -> None:
	checked_event = daysteward_event_py_module.checked_event

	def _checked(event: dict) -> dict:
		if event["title"] == "Call":
			raise ValueError("An event of that kind is refused.")
		return checked_event(event)

	monkeypatch.setattr(daysteward_event_py_module, "checked_event", _checked)
	serve(_DENTIST, "UID:b\nSUMMARY:Call\nDTSTART:20261111T170000")
	held = read()
	assert _titles(held["events"]) == ["Dentist"]
	assert held["unreadable"] == [
		{"title": "Call", "starts_at": "2026-11-11T17:00:00", "why": "An event of that kind is refused."}
	]


def test_the_read_is_written_under_the_cache_folder_in_the_order_it_happens(serve, read, grove) -> None:
	serve(
		"UID:a\nSUMMARY:Zumba\nDTSTART:20261110T150000",
		"UID:b\nSUMMARY:Art\nDTSTART:20261110T150000",
		"UID:c\nSUMMARY:Breakfast\nDTSTART:20261109T080000",
	)
	result = daysteward_feed_source_py_module.read_feed("Team Calendar", days=14)
	assert result == {
		"file": ".cache/daysteward-information-source/Team Calendar.json",
		"source": "Team Calendar",
		"from": "2026-11-01T00:00:00",
		"to": "2026-11-15T00:00:00",
		"events": 3,
		"held": 0,
		"unreadable": 0,
	}
	held = json.loads((grove / result["file"]).read_text(encoding="utf-8"))
	assert list(held) == ["source", "read_at", "from", "to", "events", "unreadable"]
	assert (held["source"], held["read_at"]) == ("Team Calendar", "2026-11-01T09:30:00")
	assert (held["from"], held["to"], held["unreadable"]) == (result["from"], result["to"], [])
	assert _titles(held["events"]) == ["Breakfast", "Art", "Zumba"]
	assert list(held["events"][0]) == [
		"key",
		"title",
		"starts_at",
		"ends_at",
		"all_day",
		"location",
		"description",
		"cancelled",
		"repeats",
		"held",
	]


@pytest.mark.parametrize(
	"written, fetched",
	[
		(f"`{_ADDRESS}`", _ADDRESS),
		(f"<{_ADDRESS}>", _ADDRESS),
		(f"{_ADDRESS}\n\nThe secret address from the calendar's settings.", _ADDRESS),
		(f"webcal://{_HOST}/team.ics", f"https://{_HOST}/team.ics"),
		(f"WEBCALS://{_HOST}/team.ics", f"https://{_HOST}/team.ics"),
		(f"http://{_HOST}/team.ics", f"http://{_HOST}/team.ics"),
	],
)
def test_the_address_is_fetched_as_the_record_holds_it(serve, read, grove, written, fetched) -> None:
	_kept(grove, name="Team Calendar", address=written)
	asked = serve(_DENTIST)
	assert _titles(read()["events"]) == ["Dentist"]
	assert asked == [fetched]


def test_the_address_never_leaves_the_record(serve, grove) -> None:
	serve(_DENTIST)
	result = daysteward_feed_source_py_module.read_feed("Team Calendar")
	written = (grove / result["file"]).read_text(encoding="utf-8")
	for text in (written, json.dumps(result)):
		assert _SECRET not in text and _HOST not in text


@pytest.mark.parametrize(
	"address", ["file:///etc/passwd", "ftp://feeds.example.test/team.ics", "team.ics", "https://", "http://[::1"]
)
def test_only_an_http_address_is_fetched(serve, grove, address) -> None:
	_kept(grove, name="Team Calendar", address=address)
	asked = serve(_DENTIST)
	with pytest.raises(ValueError, match="is fetched from an http or https address") as refused:
		daysteward_feed_source_py_module.read_feed("Team Calendar")
	assert address not in str(refused.value)
	assert asked == []


def test_a_record_with_no_address_is_refused(serve, grove) -> None:
	_kept(grove, name="Team Calendar", address=None)
	asked = serve(_DENTIST)
	with pytest.raises(ValueError, match="Team Calendar holds no `## Address`"):
		daysteward_feed_source_py_module.read_feed("Team Calendar")
	assert asked == []


def test_a_name_no_record_holds_is_refused(serve) -> None:
	serve(_DENTIST)
	with pytest.raises(ValueError, match="No source is named 'Gym'"):
		daysteward_feed_source_py_module.read_feed("Gym")


@pytest.mark.parametrize("days", [0, -3, 1.5, True, "7", None])
def test_the_days_ahead_are_a_whole_number_above_zero(serve, days) -> None:
	asked = serve(_DENTIST)
	with pytest.raises(ValueError, match="`days` takes a whole number of days, 1 or more"):
		daysteward_feed_source_py_module.read_feed("Team Calendar", days=days)
	assert asked == []


@pytest.mark.parametrize(
	"raised, said",
	[
		(urllib.error.HTTPError(_ADDRESS, 404, "Not Found", None, None), "its address answered 404"),
		(urllib.error.URLError(f"no route to {_HOST}"), "no route to its address"),
		(TimeoutError("timed out"), "timed out"),
		(
			http.client.InvalidURL(f"URL can't contain control characters. '/calendar/{_SECRET}/basic.ics'"),
			"URL can't contain control characters. 'its address'",
		),
		(ConnectionResetError(f"reset while reading {_ADDRESS}"), "reset while reading its address"),
	],
)
def test_a_feed_that_cannot_be_fetched_is_refused_without_its_address(
	monkeypatch, grove, raised, said
) -> None:
	def _fetch(address: str) -> bytes:
		raise raised

	monkeypatch.setattr(daysteward_registerbook_source_py_module, "_fetch", _fetch)
	with pytest.raises(ValueError, match="The feed of Team Calendar could not be fetched") as refused:
		daysteward_feed_source_py_module.read_feed("Team Calendar")
	assert said in str(refused.value)
	assert _SECRET not in str(refused.value) and _HOST not in str(refused.value)
	assert not (grove / ".cache").exists()


@pytest.mark.parametrize(
	"body",
	[
		b"",
		b"<!DOCTYPE html><html><body>Sign in</body></html>",
		b"BEGIN:VEVENT\r\nUID:x\r\nDTSTART:20261110T100000\r\nEND:VEVENT\r\n",
		b"\xff\xfe\x00\x00",
	],
)
def test_an_answer_that_is_not_a_calendar_is_refused(serve, grove, body) -> None:
	serve(body=body)
	with pytest.raises(ValueError, match="What the address of Team Calendar answered is not a calendar feed"):
		daysteward_feed_source_py_module.read_feed("Team Calendar")
	assert not (grove / ".cache").exists()


def test_a_calendar_with_no_event_is_read_as_empty(serve, read) -> None:
	serve()
	assert read()["events"] == []


def test_a_feed_past_the_size_a_feed_is_read_at_is_refused(serve, monkeypatch) -> None:
	monkeypatch.setattr(daysteward_registerbook_source_py_module, "_FETCH_LIMIT", 64)
	serve(_DENTIST)
	with pytest.raises(ValueError, match="The feed of Team Calendar is larger than"):
		daysteward_feed_source_py_module.read_feed("Team Calendar")


def test_the_feed_waits_for_its_parser_before_fetching(grove, capsys, monkeypatch) -> None:
	def unexpected(*args, **kwargs):
		pytest.fail("Asked for the feed without the packages to read it")

	monkeypatch.setattr(daysteward_registerbook_source_py_module, "_fetch", unexpected)
	with install_dependencies_py_module.changing_packages(grove):
		assert daysteward_feed_source_py_script.main(["--source", "Team Calendar"]) == 1
	assert "changing" in json.loads(capsys.readouterr().out)["error"]


def test_the_py_script_prints_where_the_read_is_written(serve, grove, capsys) -> None:
	serve(_STANDUP, _DENTIST)
	assert daysteward_feed_source_py_script.main(["--source", "Team Calendar", "--days", "7"]) == 0
	printed = json.loads(capsys.readouterr().out)
	assert printed["file"] == ".cache/daysteward-information-source/Team Calendar.json"
	assert (printed["to"], printed["events"]) == ("2026-11-08T00:00:00", 1)
	assert (grove / printed["file"]).exists()


def test_the_py_script_reads_thirty_days_when_given_none(serve, capsys) -> None:
	serve(_DENTIST)
	assert daysteward_feed_source_py_script.main(["--source", "Team Calendar"]) == 0
	assert json.loads(capsys.readouterr().out)["to"] == "2026-12-01T00:00:00"


def test_the_py_script_exits_1_and_says_why_on_a_feed_it_cannot_read(serve, capsys) -> None:
	serve(body=b"<html></html>")
	assert daysteward_feed_source_py_script.main(["--source", "Team Calendar"]) == 1
	assert "is not a calendar feed" in json.loads(capsys.readouterr().out)["error"]


def test_a_feed_uses_the_address_at_the_opening_commit_even_after_an_edit(serve, grove) -> None:
	commit = artifact_history_py_module.snapshot().commit
	_kept(grove, name="Team Calendar", address="https://example.test/new.ics")
	(grove / _path("Team Calendar")).write_text("Still editing.", encoding="utf-8")
	asked = serve(_DENTIST)
	daysteward_feed_source_py_module.read_feed("Team Calendar", commit=commit)
	daysteward_feed_source_py_module.read_feed("Team Calendar")
	assert asked == [_ADDRESS, "https://example.test/new.ics"]


def test_a_private_feed_address_stays_out_of_the_history_and_the_reply(serve, grove) -> None:
	key = "DAYSTEWARD_REGISTERBOOK_SOURCE_TEAM_CALENDAR"
	_kept(grove, name="Team Calendar", address=f"env:{key}")
	asked = serve(_DENTIST)
	with pytest.raises(ValueError, match=key):
		daysteward_feed_source_py_module.read_feed("Team Calendar")
	assert not asked
	private = "https://feed.example.test/issued-during-setup.ics"
	(grove / ".env").write_text(f"{key}={private}\n", encoding="utf-8")
	result = daysteward_feed_source_py_module.read_feed("Team Calendar")
	assert asked == [private]
	assert private not in artifact_history_py_module.snapshot().read_text(_path("Team Calendar"))
	assert private not in json.dumps(result)
	assert private not in (grove / result["file"]).read_text(encoding="utf-8")

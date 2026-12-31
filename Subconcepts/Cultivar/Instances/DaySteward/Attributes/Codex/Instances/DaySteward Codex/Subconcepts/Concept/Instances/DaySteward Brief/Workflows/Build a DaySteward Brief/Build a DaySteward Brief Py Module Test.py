import json
import subprocess
from datetime import datetime
from functools import cache

import pytest

import py_bootstrap

import artifact_history_py_module
import version_control_repository_py_module
import build_a_daysteward_brief_py_module
import concept_py_module
import build_a_daysteward_brief_py_script
import daysteward_event_py_module
import daysteward_registerbook_source_py_module
import insert_a_daysteward_event_py_module
import grovedb_connection_py_module
import grovedb_insert_py_module
import grovedb_migrate_py_module
import system_probe_py_module
import update_a_daysteward_event_py_module
from mdai_file_py_module import MdaiFile

# A Friday.
NOW = datetime(2026, 11, 20, 9, 30, 0)
REMINDER_DATABASE_TABLE = "daysteward_reminder"
_ARTIFACTS = f"{py_bootstrap.CULTIVAR_INSTANCES}/DaySteward/Artifacts"
BRIEF = f"{_ARTIFACTS}/DaySteward Brief Artifact/DaySteward Brief Artifact.mdai"
MDAI_BODY_SECTION_TITLES = [
	"`@Tag Hook`",
	"Summary",
	"Upcoming Reminders",
	"Upcoming Events",
	"Sources",
	"Suggested User Actions",
]

_REAL_BRIEF_PATH = build_a_daysteward_brief_py_module._brief_path


@cache
def _schemas() -> dict[str, dict]:
	held = grovedb_connection_py_module.collect_database_table_metadata()
	return {
		database_table: held[database_table]
		for database_table in (daysteward_event_py_module.DATABASE_TABLE, REMINDER_DATABASE_TABLE)
	}


@pytest.fixture(autouse=True)
def grove(tmp_path, monkeypatch) -> dict:
	schemas = _schemas()
	monkeypatch.setattr(grovedb_connection_py_module, "DEFAULT_DB_PATH", tmp_path / "grovedb.db")
	monkeypatch.setattr(grovedb_connection_py_module, "collect_database_table_metadata", lambda: schemas)
	grovedb_migrate_py_module.migrate()
	version_control_repository_py_module.start_repository("dev", root=tmp_path)
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", tmp_path)
	held = {"now": NOW, "root": tmp_path, "sources": [], "matters": []}
	monkeypatch.setattr(build_a_daysteward_brief_py_module, "_now", lambda: held["now"])
	monkeypatch.setattr(build_a_daysteward_brief_py_module, "_root", lambda: tmp_path)
	monkeypatch.setattr(build_a_daysteward_brief_py_module, "_brief_path", lambda: tmp_path / BRIEF)
	monkeypatch.setattr(system_probe_py_module, "scan_system_probe_records", lambda: held["matters"])
	monkeypatch.setattr(daysteward_registerbook_source_py_module, "records", lambda: held["sources"])
	return held


def _event(title: str, *, starts_at: str, **values) -> dict:
	return insert_a_daysteward_event_py_module.insert_event({"title": title, "starts_at": starts_at, **values})


def _reminder(title: str, *, fires_at: str, **values) -> None:
	grovedb_insert_py_module.insert(
		database_table=REMINDER_DATABASE_TABLE, row_dict={"title": title, "fires_at": fires_at, **values}
	)


def _source(grove: dict, *, name: str, written: bool = True) -> dict:
	rel = f"{_ARTIFACTS}/{name}/{name}.mdai"
	path = grove["root"] / rel
	path.parent.mkdir(parents=True)
	if written:
		path.write_text(f"# {name}\n\n---\n\n## Address\n\nhttps://example.test/a.ics\n", encoding="utf-8")
		artifact_history_py_module.commit_paths([rel], message="Set up a source")
	record = {"name": name, "kind": "DaySteward Feed Source", "path": rel}
	grove["sources"].append(record)
	return record


def _matter(grove: dict, *, name: str, body: str | None, parent: str = "DaySteward Correspondence Matter") -> None:
	rel = f"{_ARTIFACTS}/{name}/{name}.mdai"
	path = grove["root"] / rel
	path.parent.mkdir(parents=True)
	if body is not None:
		path.write_text(f"# {name}\n\n---\n\n<!-- mdai-no-lint -->\n\n---\n\n{body}", encoding="utf-8")
		artifact_history_py_module.commit_paths([rel], message="Open a matter")
	grove["matters"].append(
		{
			"concept": name,
			"concept_kind": "artifact",
			"parent_concept": parent,
			"facet": "promise_facet",
			"path": rel,
		}
	)


def _draft(grove: dict):
	(draft,) = (grove["root"] / ".cache/daysteward-brief").glob("*.mdai")
	return draft


def _brief(grove: dict) -> MdaiFile:
	return MdaiFile.from_path(_draft(grove))


def _finish(grove: dict) -> dict:
	return build_a_daysteward_brief_py_module.finish_brief(_draft(grove).relative_to(grove["root"]).as_posix())


def _items(mdai_heading_node) -> dict[str, list[str]]:
	return {item.mdai_heading: [line for line in item.mdai_heading_body_text_lines if line] for item in mdai_heading_node.mdai_headings}


def test_a_grove_that_holds_nothing_gets_a_brief_that_says_so(grove) -> None:
	result = build_a_daysteward_brief_py_module.build_brief()
	assert result == {
		"brief": _draft(grove).relative_to(grove["root"]).as_posix(),
		"previous": None,
		"commit": None,
		"reminders": 0,
		"today": 0,
		"this_week": 0,
		"sources": 0,
		"failing_sources": 0,
		"approvals": 0,
		"matters": 0,
		"uncommitted": [],
	}
	doc = _brief(grove)
	assert doc.mdai_file_title == "DaySteward Brief Artifact"
	assert doc.definition == "Built Friday, November 20, 2026, 09:30."
	assert [mdai_body_section.mdai_heading for mdai_body_section in doc.mdai_body_sections] == MDAI_BODY_SECTION_TITLES
	assert doc.get_mdai_heading("Upcoming Reminders").mdai_heading_body_text == "No reminder is set to fire today."
	assert doc.get_mdai_heading("Upcoming Events", "Today").mdai_heading_body_text == "No event today."
	assert doc.get_mdai_heading("Upcoming Events", "This Week").mdai_heading_body_text == "No event in the seven days ahead."
	assert doc.get_mdai_heading("Sources").mdai_heading_body_text == "No source is set up."
	approval = doc.get_mdai_heading("Suggested User Actions", "Event Approval")
	assert approval.mdai_heading_body_text == "No event waits for an answer."
	matters = doc.get_mdai_heading("Suggested User Actions", "Correspondence Matters Updates")
	assert matters.mdai_heading_body_text == "No matter holds a suggestion."


def test_the_brief_carries_no_lint_and_leaves_the_summary_empty(grove) -> None:
	build_a_daysteward_brief_py_module.build_brief()
	doc = _brief(grove)
	assert doc.no_lint is True
	assert "<!-- mdai-no-lint -->" in _draft(grove).read_text(encoding="utf-8")
	assert doc.get_mdai_heading("Summary").mdai_heading_body == ""


def test_today_lists_each_attending_event_still_to_end(grove) -> None:
	_event("Breakfast", starts_at="2026-11-20T08:00", ends_at="2026-11-20T09:00", attending=True)
	_event(
		"Standup",
		starts_at="2026-11-20T15:00",
		ends_at="2026-11-20T15:30",
		attending=True,
		location="Room 4",
		source="Team Calendar",
	)
	_event("Offsite", starts_at="2026-11-20", all_day=True, attending=True)
	_event("Night Shift", starts_at="2026-11-19T22:00", ends_at="2026-11-20T11:00", attending=True)
	_event("Unanswered", starts_at="2026-11-20T16:00", ends_at="2026-11-20T17:00")
	_event("Skipped", starts_at="2026-11-20T18:00", attending=False)
	result = build_a_daysteward_brief_py_module.build_brief()
	assert _items(_brief(grove).get_mdai_heading("Upcoming Events", "Today")) == {
		"Thursday, November 19, 22:00 to Friday, November 20, 11:00: Night Shift": [],
		"All day: Offsite": [],
		"15:00 to 15:30: Standup": ["Where: Room 4", "From: Team Calendar"],
	}
	assert (result["today"], result["this_week"]) == (3, 0)


def test_this_week_lists_each_attending_event_within_seven_days_with_its_weekday(grove) -> None:
	_event("Market", starts_at="2026-11-21T10:00", attending=True)
	_event("Conference", starts_at="2026-11-26", ends_at="2026-11-28", all_day=True, attending=True)
	_event("Holiday", starts_at="2026-11-22", all_day=True, attending=True)
	_event("Last Call", starts_at="2026-11-27T09:29", attending=True, trouble="The room is not given.")
	_event("A Week Out", starts_at="2026-11-27T09:30", attending=True)
	result = build_a_daysteward_brief_py_module.build_brief()
	assert _items(_brief(grove).get_mdai_heading("Upcoming Events", "This Week")) == {
		"Saturday, November 21, 10:00: Market": [],
		"Sunday, November 22, all day: Holiday": [],
		"Thursday, November 26 through Friday, November 27, all day: Conference": [],
		"Friday, November 27, 09:29: Last Call": ["Unclear: The room is not given."],
	}
	assert (result["today"], result["this_week"]) == (0, 4)


def test_an_all_day_event_that_opens_today_and_runs_on_says_through_when(grove) -> None:
	_event("Retreat", starts_at="2026-11-20", ends_at="2026-11-23", all_day=True, attending=True)
	build_a_daysteward_brief_py_module.build_brief()
	today = _items(_brief(grove).get_mdai_heading("Upcoming Events", "Today"))
	assert list(today) == ["All day, through Sunday, November 22: Retreat"]


def test_each_unapproved_event_waits_with_its_key(grove) -> None:
	dentist = _event(
		"Dentist", starts_at="2026-11-24T14:00", ends_at="2026-11-24T15:00", source="Clinic", location="Main St"
	)
	review = _event("Review", starts_at="2026-11-25T10:00", cancelled=True, source="Team Calendar")
	next_year = _event("Kickoff", starts_at="2027-01-04T10:00")
	_event("Passed", starts_at="2026-11-19T10:00", ends_at="2026-11-19T11:00")
	_event("Going", starts_at="2026-11-24T09:00", attending=True)
	result = build_a_daysteward_brief_py_module.build_brief()
	approval = _brief(grove).get_mdai_heading("Suggested User Actions", "Event Approval")
	assert _items(approval) == {
		"Tuesday, November 24, 14:00 to 15:00: Dentist": [
			"Where: Main St",
			"From: Clinic",
			f"Key: `{dentist['key']}`",
		],
		"Wednesday, November 25, 10:00: Review": [
			"Cancelled at its source.",
			"From: Team Calendar",
			f"Key: `{review['key']}`",
		],
		"Monday, January 4, 2027, 10:00: Kickoff": [f"Key: `{next_year['key']}`"],
	}
	assert result["approvals"] == 3


def test_events_of_one_batch_are_one_item_with_one_answer(grove) -> None:
	mark = "Standups, week of 2026-11-23"
	for day, trouble in (("23", None), ("24", "The time may move."), ("25", None)):
		_event(
			"Standup",
			starts_at=f"2026-11-{day}T09:00",
			ends_at=f"2026-11-{day}T09:15",
			source="Team Calendar",
			batch=mark,
			trouble=trouble,
		)
	_event("Standup", starts_at="2026-11-26T09:00", batch=mark, attending=True)
	alone = _event("Retro", starts_at="2026-11-27T16:00", batch="Retros")
	result = build_a_daysteward_brief_py_module.build_brief()
	approval = _brief(grove).get_mdai_heading("Suggested User Actions", "Event Approval")
	assert _items(approval) == {
		f"{mark}: 3 events, one answer": [
			f"Batch: `{mark}`",
			"From: Team Calendar",
			"- Monday, November 23, 09:00 to 09:15: Standup",
			"- Tuesday, November 24, 09:00 to 09:15: Standup (unclear: The time may move.)",
			"- Wednesday, November 25, 09:00 to 09:15: Standup",
		],
		"Friday, November 27, 16:00: Retro": [f"Key: `{alone['key']}`"],
	}
	assert result["approvals"] == 2


def test_the_reminders_of_today_are_listed_with_one_still_to_fire_from_before(grove) -> None:
	_reminder("Standup in ten minutes", fires_at="2026-11-20T14:50:00", body="Starts at 15:00.\nRoom 4", event_key="k1")
	_reminder("Take the bread out", fires_at="2026-11-20T08:00:00", fired_at="2026-11-20T08:00:05")
	_reminder("Call the bank", fires_at="2026-11-19T18:00:00")
	_reminder("Fired yesterday", fires_at="2026-11-19T12:00:00", fired_at="2026-11-19T12:00:02")
	_reminder("Tomorrow", fires_at="2026-11-21T00:00:00")
	result = build_a_daysteward_brief_py_module.build_brief()
	assert _items(_brief(grove).get_mdai_heading("Upcoming Reminders")) == {
		"Thursday, November 19, 18:00: Call the bank": ["Due before today, and still to fire."],
		"08:00: Take the bread out": ["Fired at 08:00."],
		"14:50: Standup in ten minutes": ["Says: Starts at 15:00. Room 4"],
	}
	assert result["reminders"] == 3


def test_a_reminder_with_no_words_of_its_own_says_its_event_as_it_is_now(grove) -> None:
	standup = _event("Standup", starts_at="2026-11-20T15:00", location="Room 4", attending=True)
	_reminder(None, fires_at="2026-11-20T14:50:00", event_key=standup["key"])
	_reminder(None, fires_at="2026-11-20T09:00:00", fired_at="2026-11-20T09:00:01", event_key="gone")
	build_a_daysteward_brief_py_module.build_brief()
	assert _items(_brief(grove).get_mdai_heading("Upcoming Reminders")) == {
		"09:00: A reminder for an event no longer on the calendar": ["Fired at 09:00."],
		"14:50: Standup": ["Says: Starts at 15:00. Where: Room 4"],
	}


def test_each_source_is_listed_with_its_last_read_and_its_last_error(grove) -> None:
	read = _source(grove, name="Team Calendar")
	daysteward_registerbook_source_py_module.read_began(read, now=datetime(2026, 11, 20, 6, 0, 0))
	daysteward_registerbook_source_py_module.read_closed(read)
	failed = _source(grove, name="Town Pool")
	daysteward_registerbook_source_py_module.read_began(failed, now=datetime(2026, 11, 19, 14, 0, 0))
	daysteward_registerbook_source_py_module.read_closed(failed)
	daysteward_registerbook_source_py_module.read_failed(failed, error="The page did not answer.", now=datetime(2026, 11, 19, 18, 0, 7))
	_source(grove, name="New Feed")
	_source(grove, name="Lost Feed", written=False)
	result = build_a_daysteward_brief_py_module.build_brief()
	assert _items(_brief(grove).get_mdai_heading("Sources")) == {
		"Team Calendar": ["Last successful read: Friday, November 20, 06:00."],
		"Town Pool": [
			"Last successful read: Thursday, November 19, 14:00.",
			"Last error: Thursday, November 19, 18:00: The page did not answer.",
		],
		"New Feed": ["Never read."],
		"Lost Feed": ["Its `@Artifact` could not be read."],
	}
	assert (result["sources"], result["failing_sources"]) == (4, 2)


def test_each_matter_that_holds_a_suggestion_is_listed_by_name(grove) -> None:
	_matter(grove, name="Kickoff with Dana", body="## Suggested User Actions\n\nReply with the two dates.\n")
	_matter(grove, name="A Draft Waits", body="## Suggested User Actions\n\n### Reply\n\nDear Sam,\n")
	_matter(grove, name="Nothing Waits", body="## Summary\n\nSettled.\n\n---\n\n## Suggested User Actions\n")
	_matter(grove, name="No Such Heading", body="## Summary\n\nSettled.\n")
	_matter(grove, name="Gone From Disk", body=None)
	_matter(grove, name="A Note", body="## Suggested User Actions\n\nRead me.\n", parent="DaySteward Note")
	result = build_a_daysteward_brief_py_module.build_brief()
	matters = _brief(grove).get_mdai_heading("Suggested User Actions", "Correspondence Matters Updates")
	assert _items(matters) == {
		"A Draft Waits": ["Its suggestions wait in `@A Draft Waits`."],
		"Kickoff with Dana": ["Its suggestions wait in `@Kickoff with Dana`."],
	}
	assert result["matters"] == 2


def test_text_from_outside_is_never_read_as_an_mdai_heading_or_a_boundary(grove) -> None:
	_event(
		"Party\n# Not a heading\n---",
		starts_at="2026-11-20T20:00",
		attending=True,
		location="---",
		trouble="## Unsure\n---\nof the place",
	)
	_reminder("Bring\n## cake", fires_at="2026-11-20T19:00:00", body="# Now\n---")
	build_a_daysteward_brief_py_module.build_brief()
	doc = _brief(grove)
	assert [mdai_body_section.mdai_heading for mdai_body_section in doc.mdai_body_sections] == MDAI_BODY_SECTION_TITLES
	assert _items(doc.get_mdai_heading("Upcoming Events", "Today")) == {
		"20:00: Party # Not a heading ---": ["Where: ---", "Unclear: ## Unsure --- of the place"]
	}
	assert _items(doc.get_mdai_heading("Upcoming Reminders")) == {"19:00: Bring ## cake": ["Says: # Now ---"]}


def test_the_brief_the_user_was_shown_is_kept_before_it_is_replaced(grove) -> None:
	assert build_a_daysteward_brief_py_module.build_brief()["previous"] is None
	doc = _brief(grove)
	doc.get_mdai_heading("Summary").set_mdai_heading_body("All quiet. One standup today.")
	doc.write()
	_finish(grove)
	shown = (grove["root"] / BRIEF).read_text(encoding="utf-8")
	grove["now"] = datetime(2026, 11, 20, 13, 30, 0)
	assert build_a_daysteward_brief_py_module.build_brief()["previous"] == BRIEF
	assert (grove["root"] / BRIEF).read_text(encoding="utf-8") == shown
	assert _brief(grove).get_mdai_heading("Summary").mdai_heading_body == ""
	assert _brief(grove).definition == "Built Friday, November 20, 2026, 13:30."


def test_a_brief_no_agent_finished_never_replaces_the_one_that_is_kept(grove) -> None:
	build_a_daysteward_brief_py_module.build_brief()
	doc = _brief(grove)
	doc.get_mdai_heading("Summary").set_mdai_heading_body("All quiet.")
	doc.write()
	_finish(grove)
	build_a_daysteward_brief_py_module.build_brief()
	kept = (grove["root"] / BRIEF).read_text(encoding="utf-8")
	assert build_a_daysteward_brief_py_module.build_brief()["previous"] == BRIEF
	assert (grove["root"] / BRIEF).read_text(encoding="utf-8") == kept
	assert "All quiet." in kept


def test_a_stub_is_no_brief_to_keep(grove) -> None:
	path = grove["root"] / BRIEF
	path.parent.mkdir(parents=True)
	path.write_text("# DaySteward Brief Artifact\n\n---\n", encoding="utf-8")
	artifact_history_py_module.commit_paths([BRIEF], message="Stub the Brief")
	assert build_a_daysteward_brief_py_module.build_brief()["previous"] is None
	assert (grove["root"] / BRIEF).read_text(encoding="utf-8") == "# DaySteward Brief Artifact\n\n---\n"
	assert [mdai_body_section.mdai_heading for mdai_body_section in _brief(grove).mdai_body_sections] == MDAI_BODY_SECTION_TITLES


def test_a_brief_that_cannot_be_read_apart_is_still_kept(grove) -> None:
	path = grove["root"] / BRIEF
	path.parent.mkdir(parents=True)
	broken = "# DaySteward Brief Artifact\n\n---\n\n## Summary\n\nOne.\n\n---\n\n## Summary\n\nTwo.\n"
	path.write_text(broken, encoding="utf-8")
	artifact_history_py_module.commit_paths([BRIEF], message="Keep a Brief with two summaries")
	assert build_a_daysteward_brief_py_module.build_brief()["previous"] == BRIEF
	assert (grove["root"] / BRIEF).read_text(encoding="utf-8") == broken


def test_a_second_build_writes_each_list_fresh_and_keeps_nothing_stale(grove) -> None:
	standup = _event("Standup", starts_at="2026-11-20T15:00", ends_at="2026-11-20T15:30")
	_reminder("Standup in ten minutes", fires_at="2026-11-20T14:50:00", fired_at="2026-11-20T14:50:02")
	build_a_daysteward_brief_py_module.build_brief()
	doc = _brief(grove)
	doc.get_mdai_heading("Summary").set_mdai_heading_body("One standup waits for an answer.")
	doc.get_mdai_heading("Suggested User Actions", "Event Approval").mdai_headings[0].set_mdai_heading_body(
		f"Key: `{standup['key']}`\n\nSuggested: a reminder ten minutes before."
	)
	doc.write()
	_finish(grove)
	update_a_daysteward_event_py_module.update_event(standup["key"], changes={"attending": True})
	grove["now"] = datetime(2026, 11, 21, 8, 0, 0)
	result = build_a_daysteward_brief_py_module.build_brief()
	written = _draft(grove).read_text(encoding="utf-8")
	for stale in ("Standup", "Suggested:", "One standup waits"):
		assert stale not in written
	assert (result["today"], result["approvals"], result["reminders"]) == (0, 0, 0)
	assert "One standup waits" in (grove["root"] / BRIEF).read_text(encoding="utf-8")


def test_the_brief_sits_in_its_own_concepts_artifacts(tmp_path, monkeypatch) -> None:
	monkeypatch.setattr(concept_py_module, "path_to_file", lambda stem: tmp_path / stem / f"{stem}.mdai")
	path = _REAL_BRIEF_PATH()
	assert path.parts[-4:] == (
		"DaySteward Brief",
		"Artifacts",
		"DaySteward Brief Artifact",
		"DaySteward Brief Artifact.mdai",
	)


def test_the_py_script_builds_the_brief_and_prints_where_it_is(grove, capsys) -> None:
	_event("Standup", starts_at="2026-11-20T15:00", attending=True)
	assert build_a_daysteward_brief_py_script.main([]) == 0
	printed = json.loads(capsys.readouterr().out)
	assert (printed["previous"], printed["today"]) == (None, 1)
	assert (grove["root"] / printed["brief"]).is_file()
	assert not (grove["root"] / BRIEF).exists()


def test_the_script_saves_only_a_completed_brief_and_keeps_a_late_draft(grove, capsys) -> None:
	main = build_a_daysteward_brief_py_script.main
	result = build_a_daysteward_brief_py_module.build_brief()
	args = ["--finish", result["brief"]]
	assert main(args) == 1
	assert "Summary" in json.loads(capsys.readouterr().out)["error"]
	assert not artifact_history_py_module.snapshot().paths()
	doc = _brief(grove)
	doc.get_mdai_heading("Summary").set_mdai_heading_body("A quiet day.")
	doc.write()
	assert main(args) == 0
	snapshot = artifact_history_py_module.snapshot()
	assert json.loads(capsys.readouterr().out) == {"brief": BRIEF, "committed": snapshot.commit}
	assert "A quiet day." in snapshot.read_text(BRIEF)
	assert not (grove["root"] / result["brief"]).exists()

	second = build_a_daysteward_brief_py_module.build_brief()
	doc = _brief(grove)
	doc.get_mdai_heading("Summary").set_mdai_heading_body("News.")
	doc.write()
	path = grove["root"] / BRIEF
	path.write_text("A late draft.", encoding="utf-8")
	assert main(["--finish", second["brief"]]) == 1
	assert BRIEF in json.loads(capsys.readouterr().out)["error"]
	assert artifact_history_py_module.snapshot().commit == snapshot.commit
	assert path.read_text(encoding="utf-8") == "A late draft."
	assert "News." in _draft(grove).read_text(encoding="utf-8")
	# The draft stops only the save. The next build still lists the day, and
	# names the file for the alert that follows.
	assert build_a_daysteward_brief_py_module.build_brief()["uncommitted"] == [BRIEF]
	assert path.read_text(encoding="utf-8") == "A late draft."


def test_a_brief_uses_committed_matter_suggestions_even_after_a_draft_deletion(grove) -> None:
	_matter(grove, name="News", body="## Suggested User Actions\n\nReply.")
	(grove["root"] / grove["matters"][0]["path"]).unlink()
	built = build_a_daysteward_brief_py_module.build_brief()
	assert built["matters"] == 1
	assert "News" in _draft(grove).read_text(encoding="utf-8")


def test_a_later_brief_wins_even_if_the_earlier_build_finishes_last(grove) -> None:
	build = build_a_daysteward_brief_py_module
	first = build.build_brief()
	second = build.build_brief()
	for result, summary in ((first, "Earlier."), (second, "Later.")):
		doc = MdaiFile.from_path(grove["root"] / result["brief"])
		doc.get_mdai_heading("Summary").set_mdai_heading_body(summary)
		doc.write()
	build.finish_brief(second["brief"])
	with pytest.raises(RuntimeError, match="DaySteward Brief Artifact"):
		build.finish_brief(first["brief"])
	assert "Later." in artifact_history_py_module.snapshot().read_text(BRIEF)
	assert "Earlier." in (grove["root"] / first["brief"]).read_text(encoding="utf-8")


def test_a_failed_save_keeps_the_finished_brief_and_reports_the_destination(grove, monkeypatch, capsys) -> None:
	result = build_a_daysteward_brief_py_module.build_brief()
	doc = _brief(grove)
	doc.get_mdai_heading("Summary").set_mdai_heading_body("A quiet day.")
	doc.write()

	def fail(*args, **kwargs):
		raise RuntimeError("Private history unavailable.")

	monkeypatch.setattr(artifact_history_py_module, "commit_paths", fail)
	assert build_a_daysteward_brief_py_script.main(["--finish", result["brief"]]) == 1
	assert BRIEF in json.loads(capsys.readouterr().out)["error"]
	assert artifact_history_py_module.snapshot().read_bytes(BRIEF) is None
	# The destination is as the save found it, and the finished Brief waits in its draft.
	assert not (grove["root"] / BRIEF).exists()
	assert "A quiet day." in _draft(grove).read_text(encoding="utf-8")


def test_a_source_held_up_by_an_uncommitted_change_needs_attention(grove) -> None:
	edited = _source(grove, name="Edited Feed")
	(grove["root"] / edited["path"]).write_text("# Edited Feed\n\nUnfinished.\n", encoding="utf-8")
	removed = _source(grove, name="Removed Feed")
	(grove["root"] / removed["path"]).unlink()
	staged = _source(grove, name="Staged Feed")
	# A change waiting in the private index while the file on disk matches.
	original = (grove["root"] / staged["path"]).read_bytes()
	(grove["root"] / staged["path"]).write_text("# Staged Feed\n", encoding="utf-8")
	history = grove["root"] / ".git" / "artifacts"
	subprocess.run(
		["git", f"--git-dir={history}", f"--work-tree={grove['root']}", "add", "-f", "--", staged["path"]],
		cwd=grove["root"], check=True, capture_output=True,
	)
	(grove["root"] / staged["path"]).write_bytes(original)
	_source(grove, name="Quiet Feed")

	result = build_a_daysteward_brief_py_module.build_brief()
	items = _items(_brief(grove).get_mdai_heading("Sources"))
	for record in (edited, removed, staged):
		assert items[record["name"]][-1] == (
			"Its file holds an uncommitted change, so each sync leaves this source alone. "
			f"Commit `{record['path']}` with `@Commit a Writeset` and the next sync reads it again."
		)
	assert items["Quiet Feed"] == ["Never read."]
	assert result["failing_sources"] == 3
	assert result["uncommitted"] == [edited["path"], removed["path"], staged["path"]]

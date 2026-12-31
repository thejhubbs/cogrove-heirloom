import sys
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType

import pytest

import py_bootstrap  # noqa: F401

import artifact_history_py_module
import heading_hook_py_module
import system_probe_py_module
import version_control_py_module


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# The Front Desk of a town library provides a `@Heading Hook` for overdue loans
# and another for holiday closures. The Front Desk knows no room by name.
#
# The Reading Room reports overdue loans and includes a subsection. The Map
# Room uses both hooks and puts its section on overdue loans under Lending.
# The Periodicals desk writes the heading path in lower case. The Music Room
# leaves an extra space after the name of the Front Desk.
#
# The Bindery only mentions overdue loans in a sentence. It asks which rooms
# keep a copy of the bound volume. The Reading Room keeps one and files its
# Guest Book as an `@Artifact` using a `@File Template`.
#
# The Front Desk prints the morning list from the reports of the rooms.
# Each room prepares a page. Once the list is printed, a room can file
# a copy under the same number as yesterday or tell of a missing copy.


# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------

# The copy contains the files listed in Staging, and the Front Desk can collect sections.
def test_the_library_is_staged_and_the_front_desk_collects(library: Path, overdue: list[dict]) -> None:
	listed = [path for path in version_control_py_module.tracked_paths(root=library) if path.startswith(f"{_LIBRARY_ROOT}/")]
	assert sorted(path for path in listed if path) == sorted(_FILES)
	assert overdue


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

# collect
#
# Each morning the Front Desk collects the sections for Reports Overdue Loans...
# ...and gets one entry per section, sorted by name, with the file and section title.
def test_each_section_for_the_hook_is_collected(overdue: list[dict]) -> None:
	assert [(section["concept"], section["path"], section["mdai_heading"]) for section in overdue] == [
		("Guest Book", _GUEST_BOOK, "Reports Overdue Loans"),
		(_MAP_ROOM, _promise_facet(_MAP_ROOM), "Reports Overdue Loans"),
		(_MUSIC_ROOM, _promise_facet(_MUSIC_ROOM), "Reports Overdue Loans"),
		(_PERIODICALS, _promise_facet(_PERIODICALS), "Reports Overdue Loans"),
		(_READING_ROOM, _promise_facet(_READING_ROOM), "Reports Overdue Loans"),
	]


#     ...And the Reading Room includes a subsection below the first line.
def test_the_answer_is_what_the_section_says_below_its_first_line(overdue: list[dict]) -> None:
	assert _answer(overdue, concept=_READING_ROOM) == _READING_ROOM_ANSWER


#     ...And the Map Room reports its loans under Lending.
def test_a_section_under_another_mdai_heading_is_collected(overdue: list[dict]) -> None:
	assert _answer(overdue, concept=_MAP_ROOM) == "A map is overdue after one day."


#     ...And the lower-case heading path from the Periodicals desk still matches.
def test_the_heading_path_is_case_insensitive(overdue: list[dict]) -> None:
	assert _answer(overdue, concept=_PERIODICALS) == "A magazine is overdue after a week."


#     ...And the Music Room leaves two spaces before the first hyphen.
def test_extra_space_after_the_provider_still_matches(overdue: list[dict]) -> None:
	assert _answer(overdue, concept=_MUSIC_ROOM) == "A score is overdue after two weeks."


#     ...And the Front Desk keeps a copy for the Bindery and says so among the hooks it provides itself.
def test_a_section_among_a_files_own_hooks_is_collected(library: Path) -> None:
	files = _shared_files(library)
	files[_promise_facet(_FRONT_DESK)] += f"\n### Keeps a Copy\n\n{_COPY}\n\nThe desk keeps one for visitors.\n".encode()
	with heading_hook_py_module.one_scan(shared_files=files):
		assert _answer(heading_hook_py_module.collect(_COPY), concept=_FRONT_DESK) == "The desk keeps one for visitors."
		assert heading_hook_py_module.disconnected() == []


# ...But the Bindery only mentions the hook in a sentence and stays off the list.
def test_a_mention_inside_a_sentence_is_no_section(overdue: list[dict]) -> None:
	assert _BINDERY not in [section["concept"] for section in overdue]


# On a holiday the Front Desk collects sections for Closes for a Holiday...
# ...and only the Map Room names that hook on the first line of a section.
def test_a_section_uses_only_the_hook_its_first_line_names(library: Path) -> None:
	assert [section["concept"] for section in heading_hook_py_module.collect(_HOLIDAY)] == [_MAP_ROOM]


# The Front Desk omits the backticks and `@` and gets the same sections.
def test_the_hook_reference_can_omit_backticks_and_at_sign(library: Path, overdue: list[dict]) -> None:
	assert heading_hook_py_module.collect(_OVERDUE.strip("`").removeprefix("@")) == overdue


# The Front Desk tries to collect sections for Opening Hours...
# ...But Opening Hours is an ordinary section of its `@Promise Facet`.
def test_an_ordinary_section_is_refused(library: Path) -> None:
	with pytest.raises(ValueError, match="does not name a `@Heading Hook`"):
		heading_hook_py_module.collect("`@Front Desk - Opening Hours`")


# ...And the Front Desk no longer provides a hook for Sells Stamps.
def test_a_missing_hook_is_refused(library: Path) -> None:
	with pytest.raises(ValueError, match="names no `@Heading Hook`"):
		heading_hook_py_module.collect("`@Front Desk - Provides a Heading Hook - Sells Stamps`")


# ...And the town has no Post Office to provide that hook either.
def test_a_missing_provider_is_refused(library: Path) -> None:
	with pytest.raises(ValueError, match="names no `@Heading Hook`.*Post Office"):
		heading_hook_py_module.collect("`@Post Office - Provides a Heading Hook - Sells Stamps`")


# disconnected
#
# Each section in the library names its hook. The Bindery's sentence and the fenced template use none.
def test_a_library_where_every_section_is_collected_has_nothing_to_report(library: Path) -> None:
	assert heading_hook_py_module.disconnected() == []
	# `@System Probe` is the one to report a file nobody can read.
	with heading_hook_py_module.one_scan(shared_files={**_shared_files(library), "Hallway/Photo.mdai": b"\xff"}):
		assert heading_hook_py_module.disconnected() == []


# The Front Desk renames a hook. The rooms and the private Guest Book still use the old name.
def test_each_section_left_with_a_retired_name_is_reported(library: Path, overdue: list[dict]) -> None:
	files = _shared_files(library)
	files[_promise_facet(_FRONT_DESK)] = files[_promise_facet(_FRONT_DESK)].replace(b"### Reports", b"### Lists")
	with heading_hook_py_module.one_scan(shared_files=files):
		problems = heading_hook_py_module.disconnected()
	assert {(path, line) for path, line, _ in problems} == {(section["path"], section["line"]) for section in overdue}
	assert all("names no `@Heading Hook`" in why for *_, why in problems)


# The Front Desk moves its hooks to its Skill. Only its `@Promise Facet` can provide them, so the rooms are left behind.
def test_a_hook_on_any_other_file_is_no_hook(library: Path) -> None:
	files = _shared_files(library)
	path = _promise_facet(_FRONT_DESK)
	files[path], hooks = files[path].split(b"## Provides", 1)
	files[path.replace("Desk.mdai", "Desk Skill.mdai")] = b"# Front Desk Skill\n\n---\n\n## Provides" + hooks
	with heading_hook_py_module.one_scan(shared_files=files):
		problems = heading_hook_py_module.disconnected()
	assert problems and all("names no `@Heading Hook`" in why for *_, why in problems)


# A room gives its section the right title and forgets the first line. The Front Desk would never hear of its loans,
# whether the section stands alone or under Lending.
@pytest.mark.parametrize("room", ["Music Room", "Map Room"])
def test_a_title_without_its_first_line_is_reported_with_the_line_it_needs(library: Path, overdue: list[dict], room: str) -> None:
	section, = [section for section in overdue if section["concept"] == room]
	files = _shared_files(library)
	lines = files[section["path"]].decode().splitlines()
	del lines[section["line"] + 1]
	files[section["path"]] = "\n".join(lines).encode()
	with heading_hook_py_module.one_scan(shared_files=files):
		assert room not in [section["concept"] for section in heading_hook_py_module.collect(_OVERDUE)]
		assert heading_hook_py_module.disconnected() == [
			(section["path"], section["line"], f"Start Reports Overdue Loans with {_OVERDUE}")
		]


# The Map Room writes the name of the list as a reference and forgets the first line.
def test_a_title_that_holds_a_reference_is_still_the_title_of_its_hook(library: Path) -> None:
	files = _shared_files(library)
	path = _promise_facet(_MAP_ROOM)
	files[path] = files[path].replace(f"### Reports Overdue Loans\n\n{_OVERDUE}\n".encode(), b"### Reports `@Overdue Loans`\n")
	with heading_hook_py_module.one_scan(shared_files=files):
		(rel, _, why), = heading_hook_py_module.disconnected()
	assert (rel, why) == (path, f"Start Reports `@Overdue Loans` with {_OVERDUE}")


# Somebody leaves a note in the hallway. No room answers for it.
def test_a_section_in_a_file_no_concept_holds_is_reported(library: Path, overdue: list[dict]) -> None:
	files = {**_shared_files(library), "Hallway/Notes.mdai": f"# Notes\n\n---\n\n## Reports Overdue Loans\n\n{_OVERDUE}\n".encode()}
	with heading_hook_py_module.one_scan(shared_files=files):
		assert heading_hook_py_module.collect(_OVERDUE) == overdue
		(path, line, why), = heading_hook_py_module.disconnected()
	assert (path, line) == ("Hallway/Notes.mdai", 5) and "never collected here" in why


def test_supplying_shared_files_for_one_scan_keeps_the_committed_guest_book(library: Path, overdue: list[dict]) -> None:
	files = _shared_files(library)
	del files[_promise_facet(_MAP_ROOM)]
	files[_GUEST_BOOK] = b"# An uncommitted guest book\n"
	with heading_hook_py_module.one_scan(shared_files=files):
		assert heading_hook_py_module.collect(_OVERDUE) == [item for item in overdue if item["concept"] != _MAP_ROOM]
		assert not heading_hook_py_module.collect(_HOLIDAY)
	assert heading_hook_py_module.collect(_OVERDUE) == overdue


def test_a_public_scan_omits_the_guest_book_without_reading_it(library: Path, overdue: list[dict], monkeypatch) -> None:
	expected = [item for item in overdue if item["path"] != _GUEST_BOOK]
	assert len(expected) < len(overdue)
	files = _shared_files(library)
	files[_GUEST_BOOK] = _GUEST_BOOK_TEXT.encode()
	with monkeypatch.context() as changes:
		changes.setattr(artifact_history_py_module, "snapshot", lambda: pytest.fail("read private files"))
		for shared in (None, files):
			with heading_hook_py_module.one_scan(shared_files=shared, include_artifacts=False):
				assert heading_hook_py_module.collect(_OVERDUE) == expected
	assert heading_hook_py_module.collect(_OVERDUE) == overdue


def test_a_scan_ends_even_if_a_check_fails(library: Path, monkeypatch) -> None:
	read = system_probe_py_module.probe_system
	calls = []

	def counted(**kwargs):
		calls.append(kwargs)
		return read(**kwargs)

	monkeypatch.setattr(system_probe_py_module, "probe_system", counted)
	path = library / _promise_facet(_MAP_ROOM)
	before = path.read_text(encoding="utf-8")
	try:
		with pytest.raises(RuntimeError, match="failed check"), heading_hook_py_module.one_scan():
			assert heading_hook_py_module.collect(_HOLIDAY)
			path.write_text("# Map Room\n\n---\n", encoding="utf-8")
			version_control_py_module.commit_paths([_promise_facet(_MAP_ROOM)], message="Withdraw the room from the notice")
			assert _promise_facet(_MAP_ROOM) in {section["path"] for section in heading_hook_py_module.collect(_OVERDUE)}
			assert len(calls) == 1
			raise RuntimeError("failed check")
		assert _promise_facet(_MAP_ROOM) not in {section["path"] for section in heading_hook_py_module.collect(_OVERDUE)}
		assert len(calls) == 2
	finally:
		path.write_text(before, encoding="utf-8")
		version_control_py_module.commit_paths([_promise_facet(_MAP_ROOM)], message="Restore the room")


# The Map Room supplies the check for its own overdue loans.
def test_the_module_belongs_to_the_consumer(library: Path, monkeypatch) -> None:
	room = ModuleType("map_room_py_module")
	monkeypatch.setitem(sys.modules, room.__name__, room)
	section, = heading_hook_py_module.collect(_HOLIDAY)
	assert heading_hook_py_module.consumer_module(section) is room


# Hook.gather
#
# A morning notice combines the rooms' lists and a line for the unreadable ledger.
@pytest.mark.parametrize("missing", ["ledger missing", "Expected a list of entries"])
def test_the_entries_from_each_room_keep_their_place(overdue: list[dict], missing: str) -> None:
	def lines(section, _):
		if section["concept"] == _MAP_ROOM:
			if missing == "ledger missing":
				raise OSError(missing)
			return None
		return [section["concept"], section["answer"]]

	hook = heading_hook_py_module.Hook(reference=_OVERDUE, respond=lines, on_error="warn")
	entries = hook.gather(report_error=lambda r: f"{r.status}: {r.section['concept']} {r.error}")
	assert entries[:5] == ["Guest Book", overdue[0]["answer"], f"warn: Map Room {missing}", _MUSIC_ROOM, overdue[2]["answer"]]
	assert entries[-2:] == [_READING_ROOM, _READING_ROOM_ANSWER]


# run
#
# The Front Desk prints a single list with all the pages the rooms prepared.
def test_the_operation_receives_all_the_prepared_pages(overdue: list[dict], tmp_path: Path) -> None:
	def prepare(section, _):
		page = tmp_path / (section["concept"] + ".txt")
		page.write_text(section["answer"], encoding="utf-8")
		return page

	recorded = []
	outcome = heading_hook_py_module.run(
		before=[heading_hook_py_module.Hook(reference=_OVERDUE, respond=prepare, on_error="fail")],
		operation=recorded.append,
	)
	pages, = recorded
	assert [(page.stem, page.read_text(encoding="utf-8")) for page in pages] == [
		(entry["concept"], entry["answer"]) for entry in overdue
	]
	assert outcome.succeeded and outcome.ok
	assert [response.section for response in outcome.before] == overdue


# The map room moves its holiday notice from the draft to the printed list.
def test_changing_only_the_declaration_moves_the_calls(overdue: list[dict]) -> None:
	calls = []

	def post(section, number):
		calls.append((section["concept"], number))

	def print_list(pages):
		calls.append("print")
		return 32

	loans = heading_hook_py_module.Hook(reference=_OVERDUE, respond=lambda section, _: calls.append(section["concept"]), on_error="fail")
	notice = heading_hook_py_module.Hook(reference=_HOLIDAY, respond=post, on_error="warn")
	rooms = [section["concept"] for section in overdue]
	heading_hook_py_module.run(before=[loans, notice], operation=print_list)
	assert calls == [*rooms, (_MAP_ROOM, None), "print"]
	calls.clear()
	heading_hook_py_module.run(before=[loans], operation=print_list, after=[notice])
	assert calls == [*rooms, "print", (_MAP_ROOM, 32)]


# Two rooms cannot prepare their pages. A third still gets to report.
@pytest.mark.parametrize("on_error", ["fail", "warn"])
def test_each_error_reaches_the_caller_before_the_operation_can_run(
	overdue: list[dict], on_error: str
) -> None:
	calls = []

	def prepare(section, _):
		concept = section["concept"]
		calls.append(concept)
		if concept == _MAP_ROOM:
			raise OSError("catalogue unavailable")
		if concept == _MUSIC_ROOM:
			return {"missing": "score"}
		return {"page": concept}

	outcome = heading_hook_py_module.run(
		before=[heading_hook_py_module.Hook(
			reference=_OVERDUE, respond=prepare, on_error=on_error, problem=lambda page: page.get("missing")
		)],
		operation=lambda pages: calls.append(("print", pages)),
		after=[heading_hook_py_module.Hook(reference=_HOLIDAY, respond=lambda section, _: calls.append("file"), on_error="warn")],
	)
	expected = [section["concept"] for section in overdue]
	assert [(r.section["path"], r.status, r.error) for r in outcome.before if r.error] == [
		(_promise_facet(_MAP_ROOM), on_error, "catalogue unavailable"),
		(_promise_facet(_MUSIC_ROOM), on_error, "score"),
	]
	if on_error == "fail":
		assert calls == expected
		assert not outcome.ok and not outcome.succeeded
		assert outcome.after == []
	else:
		pages = [{"page": name} for name in expected if name not in {_MAP_ROOM, _MUSIC_ROOM}]
		assert calls == [*expected, ("print", pages), "file"]
		assert outcome.ok and outcome.succeeded


# The Bindery looks for rooms that keep a copy only once the volume is accepted.
# Acceptance can leave yesterday's volume number in place.
@pytest.mark.parametrize("accepted", [True, False])
def test_the_provider_says_which_result_reaches_the_after_hooks(library: Path, accepted: bool, monkeypatch) -> None:
	result = {"number": 32, "accepted": accepted}
	calls = []
	collect = heading_hook_py_module.collect

	def bind(pages):
		calls.append("bind")
		return result

	def search(reference):
		calls.append(reference)
		return collect(reference)

	monkeypatch.setattr(heading_hook_py_module, "collect", search)
	outcome = heading_hook_py_module.run(
		operation=bind,
		succeeded=lambda ticket: ticket["accepted"],
		after=[heading_hook_py_module.Hook(
			reference=_COPY, respond=lambda section, ticket: calls.append((section["concept"], ticket)), on_error="warn",
		)],
	)
	assert outcome.result is result
	assert outcome.succeeded is accepted
	assert outcome.ok is accepted
	assert calls == (["bind", _COPY, (_READING_ROOM, result)] if accepted else ["bind"])


# The printer jams. A copy must never be filed for a list that was not printed.
def test_an_operation_that_raises_never_reaches_the_after_hooks(library: Path) -> None:
	def jam(pages):
		raise OSError("paper jam")

	outcome = heading_hook_py_module.run(
		operation=jam, after=[heading_hook_py_module.Hook(reference=_HOLIDAY, respond=lambda *_: pytest.fail(), on_error="warn")]
	)
	assert not outcome.ok and not outcome.succeeded
	assert outcome.error == "paper jam"
	assert outcome.after == []


# A receipt came back without a decision. The Front Desk needs the receipt to ask what went wrong.
def test_a_broken_success_check_keeps_the_result_without_granting_success(library: Path) -> None:
	receipt = {"number": 32}
	outcome = heading_hook_py_module.run(
		operation=lambda _: receipt,
		succeeded=lambda result: result["accepted"],
		after=[heading_hook_py_module.Hook(reference=_HOLIDAY, respond=lambda *_: pytest.fail(), on_error="warn")],
	)
	assert outcome.result is receipt and not outcome.ok
	assert "accepted" in outcome.error and outcome.after == []


# The Map Room loses its copy. The list stands and the other rooms file theirs.
@pytest.mark.parametrize("on_error", ["warn", "fail"])
def test_errors_after_success_leave_the_result_in_place(overdue: list[dict], on_error: str) -> None:
	def file_copy(section, number):
		if section["concept"] == _MAP_ROOM:
			raise OSError("cabinet locked")
		return number

	outcome = heading_hook_py_module.run(
		operation=lambda pages: 32,
		after=[heading_hook_py_module.Hook(reference=_OVERDUE, respond=file_copy, on_error=on_error)],
	)
	assert outcome.result == 32 and outcome.succeeded
	assert outcome.ok is (on_error == "warn")
	assert [r.value for r in outcome.after if not r.error] == [32] * (len(overdue) - 1)
	assert [(r.section["concept"], r.error) for r in outcome.after if r.error] == [(_MAP_ROOM, "cabinet locked")]


# A missing hook fails the search. The other hook still runs, and the report names the missing one.
def test_collection_failure_is_not_an_empty_list(library: Path) -> None:
	missing = "Front Desk - Provides a Heading Hook - Sells Stamps"
	outcome = heading_hook_py_module.run(
		before=[
			heading_hook_py_module.Hook(reference=missing, respond=lambda *_: pytest.fail(), on_error="fail"),
			heading_hook_py_module.Hook(reference=_HOLIDAY, respond=lambda section, _: section["concept"], on_error="fail"),
		],
		operation=lambda _: pytest.fail(),
	)
	failed, other = outcome.before
	assert failed.reference == missing and failed.section is None
	assert failed.status == "fail" and "names no" in failed.error
	assert other.value == _MAP_ROOM and not outcome.ok


# The Map Room starts and stops posting notices by editing only its own section.
def test_a_consumer_can_join_and_leave_without_changing_the_provider(library: Path) -> None:
	hook = heading_hook_py_module.Hook(reference=_HOLIDAY, respond=lambda section, _: section["concept"], on_error="fail")
	printed = []
	path = library / _promise_facet(_MAP_ROOM)
	original = path.read_text(encoding="utf-8")
	try:
		path.write_text(original.split("## Closes for a Holiday")[0], encoding="utf-8")
		assert heading_hook_py_module.run(before=[hook], operation=printed.append).ok
		version_control_py_module.commit_paths([_promise_facet(_MAP_ROOM)], message="Open for the holiday")
		assert heading_hook_py_module.run(before=[hook], operation=printed.append).ok
	finally:
		path.write_text(original, encoding="utf-8")
		version_control_py_module.commit_paths([_promise_facet(_MAP_ROOM)], message="Close for the holiday")
	assert heading_hook_py_module.run(before=[hook], operation=printed.append).ok
	assert printed == [[_MAP_ROOM], [], [_MAP_ROOM]]


# A missing notice gives a warning. The list still goes to the printer.
def test_a_collection_warning_allows_the_operation(library: Path) -> None:
	hook = heading_hook_py_module.Hook(
		reference="Front Desk - Provides a Heading Hook - Issues Tickets", respond=lambda *_: pytest.fail(), on_error="warn"
	)
	outcome = heading_hook_py_module.run(before=[hook], operation=lambda _: 32)
	assert outcome.ok and outcome.result == 32
	assert outcome.before[0].status == "warn" and outcome.before[0].section is None


# ---------------------------------------------------------------------------
# Private Unit Tests
# ---------------------------------------------------------------------------

# The public tests cover the private helpers.


# ---------------------------------------------------------------------------
# Integration Tests
# ---------------------------------------------------------------------------

# `@Artifact`
#
# The Front Desk gets the terms for guests from the Reading Room's own Guest Book.
def test_an_artifact_contributes_its_section(overdue: list[dict]) -> None:
	assert _answer(overdue, concept="Guest Book") == "A guest's loan is overdue at closing."


# A saved change is open to the editor. The Front Desk follows only the
# committed section, even across a rename made during collection.
def test_a_hook_takes_the_private_name_and_text_from_one_commit(library: Path, test_grove: Path, monkeypatch) -> None:
	book = test_grove / _GUEST_BOOK
	visitors = _GUEST_BOOK.replace("Guest Book", "Visitors")
	_write(book, text=_GUEST_BOOK_TEXT)
	assert _GUEST_BOOK not in {s["path"] for s in heading_hook_py_module.collect(_OVERDUE)}
	artifact_history_py_module.commit_paths([_GUEST_BOOK], message="Guest loans")
	_write(book, text=_GUEST_BOOK_TEXT.replace("closing", "noon"))
	assert _answer(heading_hook_py_module.collect(_OVERDUE), concept="Guest Book").endswith("closing.")
	book.unlink()
	_write(test_grove / visitors, text=_GUEST_BOOK_TEXT.replace("Guest Book", "Visitors").replace("closing", "noon"))
	assert visitors in {r["path"] for r in system_probe_py_module.scan_system_probe_records(on_disk=True)}
	discover = system_probe_py_module.scan_system_probe_records

	def change_after_listing(**kwargs):
		records = discover(**kwargs)
		artifact_history_py_module.commit_paths([_GUEST_BOOK, visitors], message="Visitor loans")
		return records

	with monkeypatch.context() as patch:
		patch.setattr(system_probe_py_module, "scan_system_probe_records", change_after_listing)
		sections = heading_hook_py_module.collect(_OVERDUE)
		assert _answer(sections, concept="Guest Book").endswith("closing.")
		assert visitors not in {s["path"] for s in sections}
	sections = heading_hook_py_module.collect(_OVERDUE)
	assert _GUEST_BOOK not in {s["path"] for s in sections}
	assert _answer(sections, concept="Visitors").endswith("noon.")


def test_a_completed_scan_supplies_both_hooks_and_their_readers(library: Path) -> None:
	with heading_hook_py_module.one_scan():
		records = [r for r in heading_hook_py_module.records() if r["path"] != _promise_facet(_MAP_ROOM)]
		assert heading_hook_py_module.collect(_HOLIDAY)
		with heading_hook_py_module.one_scan(system_probe_records=records):
			assert heading_hook_py_module.records() is records
			assert not heading_hook_py_module.collect(_HOLIDAY)
		assert heading_hook_py_module.collect(_HOLIDAY)
	with pytest.raises(ValueError, match="completed scan"), heading_hook_py_module.one_scan(
		system_probe_records=records, shared_files={},
	):
		pass


def test_a_response_uses_the_version_selected_for_collection(library: Path, test_grove: Path) -> None:
	book = test_grove / _GUEST_BOOK
	_write(book, text=_GUEST_BOOK_TEXT)
	artifact_history_py_module.commit_paths([_GUEST_BOOK], message="Guest loans")

	def answer(section, result):
		if section["path"] == _GUEST_BOOK:
			_write(book, text=_GUEST_BOOK_TEXT.replace("closing", "noon"))
			artifact_history_py_module.commit_paths([_GUEST_BOOK], message="New deadline")
			return [artifact_history_py_module.snapshot().read_text(_GUEST_BOOK)]
		return []

	hook = heading_hook_py_module.Hook(reference=_OVERDUE, respond=answer, on_error="fail")
	with heading_hook_py_module.one_scan():
		assert hook.gather(report_error=lambda response: response.error) == [_GUEST_BOOK_TEXT]
		assert artifact_history_py_module.snapshot().read_text(_GUEST_BOOK) == _GUEST_BOOK_TEXT
	assert artifact_history_py_module.snapshot().read_text(_GUEST_BOOK) == _GUEST_BOOK_TEXT.replace("closing", "noon")


def test_shared_promise_facets_use_the_requested_commit_even_with_a_private_section(library: Path, monkeypatch) -> None:
	head = version_control_py_module.current_commit()
	monkeypatch.setattr(system_probe_py_module, "scan_system_probe_records", lambda **_: pytest.fail("read private files"))
	sections = heading_hook_py_module.collect(_OVERDUE, shared_promise_facets_at=head)
	assert [section["concept"] for section in sections] == [_MAP_ROOM, _MUSIC_ROOM, _PERIODICALS, _READING_ROOM]


# The same section in the fenced `@File Template` contributes nothing.
def test_a_fenced_copy_of_the_section_is_left_out(library: Path, overdue: list[dict]) -> None:
	assert _GUEST_BOOK_TEXT in (library / _TEMPLATE).read_text(encoding="utf-8")
	assert _TEMPLATE not in [section["path"] for section in overdue]


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

_LIBRARY_ROOT = "Subconcepts/Cultivar/Instances/Town Library"
_CONCEPTS = "Subconcepts/Cultivar/Instances/Town Library/Attributes/Codex/Instances/Town Library Codex/Subconcepts/Concept/Instances"
_FRONT_DESK = "Front Desk"
_READING_ROOM = "Reading Room"
_MAP_ROOM = "Map Room"
_MUSIC_ROOM = "Music Room"
_PERIODICALS = "Periodicals"
_BINDERY = "Bindery"

# Each room names the `@Heading Hook` on the first line of its section.
_OVERDUE = "`@Front Desk - Provides a Heading Hook - Reports Overdue Loans`"
_HOLIDAY = "`@Front Desk - Provides a Heading Hook - Closes for a Holiday`"
_COPY = "`@Bindery - Provides a Heading Hook - Keeps a Copy`"

# What the Reading Room says below the first line of its section.
_READING_ROOM_ANSWER = (
	"A rare book is overdue if it is still out when the room closes.\n\n"
	"### Before Closing\n\n"
	"Tell the librarian on duty."
)


# The path to a room’s `@Promise Facet` from the `@Folder - Root` of the `@Grove`.
def _promise_facet(concept: str) -> str:
	return f"{_CONCEPTS}/{concept}/{concept}.mdai"


# The Guest Book is filed locally from the Reading Room's shared template.
_GUEST_BOOK = f"{_CONCEPTS}/Reading Room/Artifacts/Guest Book/Guest Book.mdai"
_GUEST_BOOK_TEXT = (
	"# Guest Book\n\n---\n\n"
	f"## Reports Overdue Loans\n\n{_OVERDUE}\n\nA guest's loan is overdue at closing.\n"
)
_TEMPLATE = f"{_CONCEPTS}/Reading Room/Reading Room File Template.mdai"


# Each file of the library that git tracks, by its path from the `@Grove`
# `@Folder - Root`, with what it says.
_FILES: dict[str, str] = {
	_promise_facet(_FRONT_DESK): (
		"# Front Desk\n\n---\n\n"
		"## Opening Hours\n\nNine to five.\n\n---\n\n"
		"## Provides a `@Heading Hook`\n\n"
		"### Reports Overdue Loans\n\nA room says what can fall overdue.\n\n"
		"### Closes for a Holiday\n\nA room says what it locks away.\n"
	),
	_promise_facet(_READING_ROOM): (
		"# Reading Room\n\n---\n\n"
		f"## Reports Overdue Loans\n\n{_OVERDUE}\n\n{_READING_ROOM_ANSWER}\n\n---\n\n"
		f"## Keeps a Copy\n\n{_COPY}\n\nFile the volume under the number on the receipt.\n"
	),
	_promise_facet(_MAP_ROOM): (
		"# Map Room\n\n---\n\n"
		"## Lending\n\nA map leaves the room for one day.\n\n"
		f"### Reports Overdue Loans\n\n{_OVERDUE}\n\nA map is overdue after one day.\n\n---\n\n"
		f"## Closes for a Holiday\n\n{_HOLIDAY}\n\nThe atlas case is locked.\n"
	),
	_promise_facet(_MUSIC_ROOM): (
		"# Music Room\n\n---\n\n"
		"## Reports Overdue Loans\n\n`@Front Desk  - Provides a Heading Hook - Reports Overdue Loans`\n\nA score is overdue after two weeks.\n"
	),
	_promise_facet(_PERIODICALS): (
		"# Periodicals\n\n---\n\n"
		"## Reports Overdue Loans\n\n`@Front Desk - provides a heading hook - reports overdue loans`\n\nA magazine is overdue after a week.\n"
	),
	_promise_facet(_BINDERY): (
		"# Bindery\n\n---\n\n"
		f"## Repairs\n\nA book under repair is never lent, so the Bindery does not use {_OVERDUE}.\n\n---\n\n"
		"## Provides a `@Heading Hook`\n\n"
		"### Keeps a Copy\n\nAfter a volume is accepted, send the receipt to each room that keeps a copy. An error warns.\n"
	),
	_TEMPLATE: (
		"# Reading Room File Template\n\n---\n\n"
		f"## Format\n\n```mdai\n{_GUEST_BOOK_TEXT}```\n"
	),
}


def _write(path: Path, *, text: str) -> None:
	path.parent.mkdir(parents=True, exist_ok=True)
	path.write_bytes(text.encode("utf-8"))


def _shared_files(library: Path) -> dict[str, bytes]:
	return version_control_py_module.files_at(commit=version_control_py_module.current_commit(root=library), root=library)


# The text below the hook reference in a room’s section.
def _answer(sections: list[dict], *, concept: str) -> str:
	(section,) = [section for section in sections if section["concept"] == concept]
	return section["answer"]


# The Guest Book goes into the library's private history.
@pytest.fixture(scope="module")
def library(open_test_grove, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
	with open_test_grove(tmp_path_factory.mktemp("library")) as grove:
		for path, text in _FILES.items():
			_write(grove / path, text=text)
		version_control_py_module.commit_paths(["."], message="The library opens", root=grove)
		_write(grove / _GUEST_BOOK, text=_GUEST_BOOK_TEXT)
		artifact_history_py_module.commit_paths([_GUEST_BOOK], message="Guest loans")
		yield grove


# What the Front Desk collects for Reports Overdue Loans.
@pytest.fixture(scope="module")
def overdue(library: Path) -> list[dict]:
	return heading_hook_py_module.collect(_OVERDUE)

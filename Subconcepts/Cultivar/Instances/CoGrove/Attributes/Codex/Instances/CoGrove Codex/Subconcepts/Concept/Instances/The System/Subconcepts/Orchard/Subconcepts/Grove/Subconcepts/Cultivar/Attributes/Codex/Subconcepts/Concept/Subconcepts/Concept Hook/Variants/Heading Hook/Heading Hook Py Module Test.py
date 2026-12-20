from collections.abc import Iterator
from pathlib import Path

import pytest

import py_bootstrap  # noqa: F401

import heading_hook_py_module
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
# The Bindery only mentions the hook in a sentence. The Reading Room files
# its Guest Book as an `@Artifact` using a `@File Template`.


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
		(_MAP_ROOM, _spec(_MAP_ROOM), "Reports Overdue Loans"),
		(_MUSIC_ROOM, _spec(_MUSIC_ROOM), "Reports Overdue Loans"),
		(_PERIODICALS, _spec(_PERIODICALS), "Reports Overdue Loans"),
		(_READING_ROOM, _spec(_READING_ROOM), "Reports Overdue Loans"),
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
# ...But Opening Hours is an ordinary section of its `@Spec`.
def test_an_ordinary_section_is_refused(library: Path) -> None:
	with pytest.raises(ValueError, match="does not name a `@Heading Hook`"):
		heading_hook_py_module.collect("`@Front Desk - Opening Hours`")


# ...And the Front Desk no longer provides a hook for Sells Stamps.
def test_a_missing_hook_is_refused(library: Path) -> None:
	with pytest.raises(ValueError, match="names no `@Heading Hook`"):
		heading_hook_py_module.collect("`@Front Desk - Provides a Heading Hook - Sells Stamps`")


# ...And the town has no Post Office to provide that hook either.
def test_a_missing_provider_is_refused(library: Path) -> None:
	with pytest.raises(ValueError, match="cannot be resolved to a `@Heading Hook`"):
		heading_hook_py_module.collect("`@Post Office - Provides a Heading Hook - Sells Stamps`")


def test_a_scan_ends_even_if_a_check_fails(library: Path, monkeypatch) -> None:
	probe = heading_hook_py_module.system_probe_py_module
	read = probe.probe_system
	calls = []

	def counted(**kwargs):
		calls.append(kwargs)
		return read(**kwargs)

	monkeypatch.setattr(probe, "probe_system", counted)
	path = library / _GUEST_BOOK
	before = path.read_text(encoding="utf-8")
	try:
		with pytest.raises(RuntimeError, match="failed check"), heading_hook_py_module.one_scan():
			assert heading_hook_py_module.collect(_HOLIDAY)
			path.write_text("# Guest Book\n\n---\n", encoding="utf-8")
			assert _GUEST_BOOK in {section["path"] for section in heading_hook_py_module.collect(_OVERDUE)}
			assert len(calls) == 1
			raise RuntimeError("failed check")
		assert _GUEST_BOOK not in {section["path"] for section in heading_hook_py_module.collect(_OVERDUE)}
		assert len(calls) == 2
	finally:
		path.write_text(before, encoding="utf-8")


# ---------------------------------------------------------------------------
# Private Unit Tests
# ---------------------------------------------------------------------------

# The tests of `collect` cover the private helpers.


# ---------------------------------------------------------------------------
# Integration Tests
# ---------------------------------------------------------------------------

# `@Artifact`
#
# The Front Desk gets the terms for guests from the Reading Room's own Guest Book.
def test_an_artifact_contributes_its_section(overdue: list[dict]) -> None:
	assert _answer(overdue, concept="Guest Book") == "A guest's loan is overdue at closing."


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

# What the Reading Room says below the first line of its section.
_READING_ROOM_ANSWER = (
	"A rare book is overdue if it is still out when the room closes.\n\n"
	"### Before Closing\n\n"
	"Tell the librarian on duty."
)


# The path to a room’s `@Spec` from the `@Folder - Root` of the `@Grove`.
def _spec(concept: str) -> str:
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
	_spec(_FRONT_DESK): (
		"# Front Desk\n\n---\n\n"
		"## Opening Hours\n\nNine to five.\n\n---\n\n"
		"## Provides a `@Heading Hook`\n\n"
		"### Reports Overdue Loans\n\nA room says what can fall overdue.\n\n"
		"### Closes for a Holiday\n\nA room says what it locks away.\n"
	),
	_spec(_READING_ROOM): (
		"# Reading Room\n\n---\n\n"
		f"## Reports Overdue Loans\n\n{_OVERDUE}\n\n{_READING_ROOM_ANSWER}\n"
	),
	_spec(_MAP_ROOM): (
		"# Map Room\n\n---\n\n"
		"## Lending\n\nA map leaves the room for one day.\n\n"
		f"### Reports Overdue Loans\n\n{_OVERDUE}\n\nA map is overdue after one day.\n\n---\n\n"
		f"## Closes for a Holiday\n\n{_HOLIDAY}\n\nThe atlas case is locked.\n"
	),
	_spec(_MUSIC_ROOM): (
		"# Music Room\n\n---\n\n"
		"## Reports Overdue Loans\n\n`@Front Desk  - Provides a Heading Hook - Reports Overdue Loans`\n\nA score is overdue after two weeks.\n"
	),
	_spec(_PERIODICALS): (
		"# Periodicals\n\n---\n\n"
		"## Reports Overdue Loans\n\n`@Front Desk - provides a heading hook - reports overdue loans`\n\nA magazine is overdue after a week.\n"
	),
	_spec(_BINDERY): (
		"# Bindery\n\n---\n\n"
		f"## Repairs\n\nA book under repair is never lent, so the Bindery does not use {_OVERDUE}.\n"
	),
	_TEMPLATE: (
		"# Reading Room File Template\n\n---\n\n"
		f"## Format\n\n```mdai\n{_GUEST_BOOK_TEXT}```\n"
	),
}


def _write(path: Path, *, text: str) -> None:
	path.parent.mkdir(parents=True, exist_ok=True)
	path.write_bytes(text.encode("utf-8"))


# The text below the hook reference in a room’s section.
def _answer(sections: list[dict], *, concept: str) -> str:
	(section,) = [section for section in sections if section["concept"] == concept]
	return section["answer"]


# Commit the library in the test `@Grove`, then add the untracked Guest Book.
@pytest.fixture(scope="module")
def library(open_test_grove, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
	with open_test_grove(tmp_path_factory.mktemp("library")) as grove:
		for path, text in _FILES.items():
			_write(grove / path, text=text)
		version_control_py_module.commit_paths(["."], message="The library opens", root=grove)
		_write(grove / _GUEST_BOOK, text=_GUEST_BOOK_TEXT)
		yield grove


# What the Front Desk collects for Reports Overdue Loans.
@pytest.fixture(scope="module")
def overdue(library: Path) -> list[dict]:
	return heading_hook_py_module.collect(_OVERDUE)

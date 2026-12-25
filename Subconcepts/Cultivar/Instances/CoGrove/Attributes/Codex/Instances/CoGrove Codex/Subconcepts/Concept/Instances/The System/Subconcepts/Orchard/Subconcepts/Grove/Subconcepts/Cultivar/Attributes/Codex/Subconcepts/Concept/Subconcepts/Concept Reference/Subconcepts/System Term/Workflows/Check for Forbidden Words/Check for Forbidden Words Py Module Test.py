from collections.abc import Iterator
from pathlib import Path

import pytest

import py_bootstrap

import check_for_forbidden_words_py_module
import mdai_file_py_module
import mdai_linter_py_module
import system_term_py_module
import version_control_py_module


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# A bookshop forbids the word "book" anywhere it is written bare, watches
# "tome", and allows "book club". A clerk writes the shelf notes, and changes
# one file at a time: the notes themselves, the same notes kept as an
# Artifact, the same notes marked no-lint, and a price list in code.
#
# Each test below reads what the clerk changed. Staging, at the foot of this
# file, holds the System Term and each file as the clerk wrote it.


# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------

# The forbidden word in the notes is found on its line, with how to reword it.
def test_the_forbidden_word_in_the_notes_is_found(shop: Path) -> None:
	findings = check_for_forbidden_words_py_module.check_for_forbidden_words([_NOTES_PATH])
	assert findings == [{
		"path": _NOTES_PATH,
		"line": 8,
		"word": "book",
		"system_term": "Book as a System Term",
		"message": (
			'"book" stands bare, and `@Book as a System Term` forbids it: '
			"write the `@Concept Reference` it means, or another word"
		),
	}]


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

# check_for_forbidden_words
#
# The clerk changes one file...

def test_a_term_and_the_notes_follow_the_same_commit(test_grove: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	term = test_grove / _FILED
	term.parent.mkdir(parents=True, exist_ok=True)
	term.write_text(_SYSTEM_TERM)
	notes = test_grove / _NOTES_PATH
	notes.parent.mkdir(parents=True, exist_ok=True)
	notes.write_text(_NOTES)
	first = version_control_py_module.commit_paths([_FILED.as_posix(), _NOTES_PATH], message="Forbid book")

	def warnings(commit: str | None = None) -> list[str]:
		return [
			row["word"] for row in check_for_forbidden_words_py_module.check_for_forbidden_words(
				[_NOTES_PATH], commit=commit
			)
		]

	term.write_text(_SYSTEM_TERM.replace('"book"\n', '"book", "tome"\n'))
	assert warnings() == ["book"]
	before = mdai_linter_py_module.lint_ecosystem()["findings_by_path"].get(_FILED.as_posix(), [])
	assert not any(item["code"] == "system-term-word-misplaced" for item in before)
	version_control_py_module.commit_paths([_FILED.as_posix()], message="File a conflicting term")
	findings = mdai_linter_py_module.lint_ecosystem()["findings_by_path"][_FILED.as_posix()]
	assert any(item["code"] == "system-term-word-misplaced" for item in findings)

	term.write_text(_SYSTEM_TERM.split("## Watches")[0] + '## Watches\n\n"book"\n\n---\n\n## Forbids\n\n"tome"\n')
	writeset = version_control_py_module.commit_paths([_FILED.as_posix()], message="Forbid tome instead")
	notes.write_text("# Shelf Notes\n")
	assert warnings() == ["tome"]
	version_control_py_module.commit_paths([_NOTES_PATH], message="Empty the notes")
	assert warnings() == []
	monkeypatch.setattr(py_bootstrap, "CALL_COMMIT", first)
	assert warnings() == ["book"]
	assert warnings(writeset) == ["tome"]


# An absolute path reads as its `@Grove - Path` does.
def test_an_absolute_path_is_read_as_its_grove_path(shop: Path) -> None:
	findings = check_for_forbidden_words_py_module.check_for_forbidden_words(
		[str(shop / _NOTES_PATH)]
	)
	assert [finding["path"] for finding in findings] == [_NOTES_PATH]


# The check skips a file under Artifacts even when the same prose would draw a warning elsewhere.
def test_an_artifact_is_left_out(shop: Path) -> None:
	assert check_for_forbidden_words_py_module.check_for_forbidden_words([_ARTIFACT_PATH]) == []


# Notes marked no-lint are left out.
def test_a_file_marked_no_lint_is_left_out(shop: Path) -> None:
	assert check_for_forbidden_words_py_module.check_for_forbidden_words([_NO_LINT_PATH]) == []


# A price list in code, and a file that is gone, add nothing.
def test_code_and_a_missing_file_add_nothing(shop: Path) -> None:
	assert check_for_forbidden_words_py_module.check_for_forbidden_words(
		[_CODE_PATH, "Shop/Gone.mdai"]
	) == []


# ---------------------------------------------------------------------------
# Private Unit Tests
# ---------------------------------------------------------------------------

# _text_findings
#
# We hold the notes up against the shop's System Term alone...

# The watched and the allowed words stand, and the bare forbidden one is found.
def test_only_the_forbidden_word_is_a_finding() -> None:
	findings = check_for_forbidden_words_py_module._text_findings(
		_NOTES, rel=_NOTES_PATH, terms=(_BOOK,)
	)
	assert [(finding["line"], finding["word"]) for finding in findings] == [(8, "book")]


# _is_read
#
# We ask whether a file is read at all...

# Notes that will not parse as an Mdai File still hold their words.
def test_a_file_that_will_not_parse_is_still_read(monkeypatch: pytest.MonkeyPatch) -> None:
	def refuse(text: str) -> mdai_file_py_module.MdaiFile:
		raise ValueError("no shape")

	monkeypatch.setattr(mdai_file_py_module.MdaiFile, "from_text", refuse)
	assert check_for_forbidden_words_py_module._is_read(_NOTES, rel=_NOTES_PATH)


# ---------------------------------------------------------------------------
# Integration Tests
# ---------------------------------------------------------------------------

# The Smoke test reads the System Term the shop filed in its copy of the
# `@Grove`, so it already runs the whole path from the walk to each finding.


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

# The System Term as the shop wrote it.
_SYSTEM_TERM = (
	"# Book as a System Term\n"
	"\n"
	"---\n"
	"\n"
	"## Catch\n"
	"\n"
	'"book", "tome"\n'
	"\n"
	"---\n"
	"\n"
	"## `@Concept`s\n"
	"\n"
	"`@Book`, where it is bound.\n"
	"\n"
	"---\n"
	"\n"
	"## Allows\n"
	"\n"
	'"book club"\n'
	"\n"
	"---\n"
	"\n"
	"## Watches\n"
	"\n"
	'"tome"\n'
	"\n"
	"---\n"
	"\n"
	"## Forbids\n"
	"\n"
	'"book"\n'
)

# The shelf notes. Line 8 holds the forbidden word.
_NOTES = (
	"# Shelf Notes\n"
	"\n"
	"---\n"
	"\n"
	"## Shelf\n"
	"\n"
	"A `@Book` sits by the book club, and so does a tome.\n"
	"Each book is priced at the till.\n"
)

_NO_LINT_NOTES = _NOTES.replace("---\n", "---\n\n<!-- mdai-no-lint -->\n\n---\n", 1)

_PRICE_LIST = "# Each book is priced at the till.\nPRICE = 5\n"

# Where the shop files its System Term, from the `@Grove` `@Folder - Root`.
_FILED = (
	Path(__file__).resolve().parents[2].relative_to(py_bootstrap.GROVE_FOLDER_ROOT)
	/ "Instances"
	/ "Book as a System Term"
	/ "Book as a System Term.mdai"
)

_NOTES_PATH = "Shop/Shelf Notes.mdai"
_NO_LINT_PATH = "Shop/Quiet Notes.mdai"
_CODE_PATH = "Shop/prices.py"
_ARTIFACT_PATH = "Subconcepts/Cultivar/Instances/Shop/Artifacts/Shelf Notes/Shelf Notes.mdai"

_FILES = {
	str(_FILED): _SYSTEM_TERM,
	_NOTES_PATH: _NOTES,
	_NO_LINT_PATH: _NO_LINT_NOTES,
	_CODE_PATH: _PRICE_LIST,
	_ARTIFACT_PATH: _NOTES,
}

_BOOK = system_term_py_module.read_system_term(
	mdai_file_py_module.MdaiFile.from_text(_SYSTEM_TERM)
)


# The System Term and each file of the clerk, written in one copy of the
# `@Grove` and committed there. No test changes the copy.
@pytest.fixture(scope="module")
def shop(open_test_grove, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
	with open_test_grove(tmp_path_factory.mktemp("shop")) as grove:
		for rel, text in _FILES.items():
			path = grove / rel
			path.parent.mkdir(parents=True, exist_ok=True)
			path.write_text(text, encoding="utf-8")
		version_control_py_module.commit_paths(["."], message="The shop writes its notes", root=grove)
		yield grove

from collections.abc import Iterator
import json
from pathlib import Path

import pytest

import py_bootstrap

import review_a_system_term_py_module
import system_term_py_module
import version_control_py_module


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# A bookshop sells the Paper Book. The entry for “book” also lists “volume”,
# “tome” and “book club”. The reviewer needs to see each use in context.
#
# The shop's own page still holds the word in an `@Mdai Body Section - Title`, in
# prose, in backticks and in a fence. The Paper Book holds it in a `@Comment`, a
# name and a string of its code, in a string of its test, and in a README. The
# shop also keeps a Quire Ledger, and writes "quire" alone on its page.
#
# Staging, at the foot of this file, lists each file and writes the shop into
# a copy of the `@Grove`. The copy holds the real `@Grove` too, so each test
# reads only what the shop wrote.


# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------

# The shop's word is reviewed to its end, and the file of its rows is written.
def test_a_review_runs_and_writes_its_rows(shop: Path, the_review: dict) -> None:
	assert the_review["system_term"] == "Book as a System Term"
	assert the_review["written"] is True
	assert (shop / the_review["rows_path"]).is_file()


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

# list_mentions
#
# We list each place the shop wrote its word...

# Each row gives the expression and where to read it.
def test_each_mention_is_listed_with_its_place(the_rows: list[dict]) -> None:
	assert _shop_rows(the_rows) == [
		(_PAGE, _line("## The Book Shelf"), "mdai heading", "book"),
		(_PAGE, _line("Each book is priced"), "prose", "book"),
		(_PAGE, _line("The book club meets"), "prose", "book club"),
		(_PAGE, _line("A tome is a"), "prose", "tome"),
		(_PAGE, _line("A tome is a"), "backticks", "book"),
		(_PAGE, _line("One paper book is kept"), "prose", "book"),
		(_PAGE, _line("One volume per"), "fence", "volume"),
		(_TEST, 1, "string in test", "book"),
		(_CODE, 1, "comment", "book"),
		(_CODE, 2, "name", "book"),
		(_CODE, 3, "string", "book"),
		(_README, 1, "plain file", "book"),
	]


# review
#
# We review the shop's word, and ask for its prose in batches...

# The file of rows holds what `list_mentions` gave.
def test_the_rows_file_holds_each_mention(
	shop: Path, the_review: dict, the_rows: list[dict]
) -> None:
	rows = json.loads((shop / the_review["rows_path"]).read_text(encoding="utf-8"))
	assert _shop_rows(rows) == _shop_rows(the_rows)
	assert set(rows[0]) == {"path", "line", "place", "word", "text"}
	assert the_review["entries"] == ["Book as a System Term"]
	assert the_review["counts"]["prose"]["book club"] >= 1


# A batch is kept to the places asked for, and names each line it holds.
def test_a_batch_holds_only_the_places_asked_for(shop: Path, the_review: dict) -> None:
	text = "".join(
		(shop / batch["path"]).read_text(encoding="utf-8")
		for batch in the_review["batches"]
	)
	page = text.split(f"===== {_PAGE}\n", 1)[1].split("\n=====", 1)[0]
	assert [line.split(" | ")[0].split() for line in page.strip().split("\n")] == [
		[str(_line("Each book is priced")), "prose", "book"],
		[str(_line("The book club meets")), "prose", "book", "club"],
		[str(_line("A tome is a")), "prose", "tome"],
		[str(_line("One paper book is kept")), "prose", "book"],
	]
	assert _CODE not in text


# A clerk starts with a synonym and finds the entry without taking on all its words.
def test_a_synonym_finds_the_entry_and_searches_only_that_word(shop: Path) -> None:
	payload = review_a_system_term_py_module.review("Tome")
	assert payload["written"] is False
	assert payload["entries"] == ["Book as a System Term"]
	rows = json.loads((shop / payload["rows_path"]).read_text(encoding="utf-8"))
	assert _shop_rows(rows) == [(_PAGE, _line("A tome is a"), "prose", "tome")]


# A word with no entry still gives the reviewer its uses.
def test_a_word_with_no_system_term_is_listed_alone(shop: Path) -> None:
	payload = review_a_system_term_py_module.review("regular")
	assert payload["written"] is False
	assert payload["entries"] == []
	rows = json.loads((shop / payload["rows_path"]).read_text(encoding="utf-8"))
	assert _shop_rows(rows) == [
		(_PAGE, _line("One paper book is kept"), "prose", "regular"),
	]


# survey
#
# We ask which word to review next...

# "Paper book" stands bare once, and is counted for the Paper Book alone.
def test_a_full_name_is_counted_before_the_word_inside_it(shop: Path, the_survey: dict) -> None:
	names = {entry["name"]: entry for entry in the_survey["names"]}
	assert names["Paper Book"]["lines"] == 1
	assert names["Paper Book"]["settled"] is False


# "Quire" alone stands in an `@Mdai Body Section - Title` and a line of the Quire
# Ledger, and nobody has settled it.
def test_a_word_from_a_longer_name_is_counted_where_it_stands_alone(shop: Path, the_survey: dict) -> None:
	short = {entry["word"]: entry for entry in the_survey["short_forms"]}
	assert short["quire"] == {
		"word": "quire",
		"lines": 2,
		"mdai_heading_lines": 1,
		"files": 1,
		"settled": False,
		"names": ["Quire Ledger"],
	}


# "Book" is a word the shop has settled.
def test_a_word_a_system_term_holds_is_marked_settled(shop: Path, the_survey: dict) -> None:
	short = {entry["word"]: entry for entry in the_survey["short_forms"]}
	assert short["book"]["settled"] is True


# ---------------------------------------------------------------------------
# Private Unit Tests
# ---------------------------------------------------------------------------

# _file_rows
#
# The shop has no page written in JavaScript, so one is read here...

# A `@Comment`, a string and a template string each give their place.
def test_a_javascript_file_gives_a_comment_a_string_and_a_name() -> None:
	text = (
		"// Ring up each book.\n"
		"const bookCount = 0;\n"
		"const label = `one book for ${bookCount}`;\n"
	)
	rows = review_a_system_term_py_module._file_rows(text, rel="till.js", term=_BOOK)
	assert [(row["line"], row["place"]) for row in rows] == [
		(1, "comment"),
		(2, "name"),
		(3, "string"),
		(3, "name"),
	]


# A pattern that holds a backtick opens no string, so the `@Comment` after it
# is still read as one.
def test_a_regular_expression_opens_no_string() -> None:
	text = "const TICK = /`[^`]+`/g;\n// Ring up each book.\n"
	rows = review_a_system_term_py_module._file_rows(text, rel="till.js", term=_BOOK)
	assert [(row["line"], row["place"]) for row in rows] == [(2, "comment")]


# A `@Concept Reference` in a message is how the shop means to write it.
def test_a_concept_reference_in_a_string_is_no_mention() -> None:
	text = 'raise ValueError(f"`@Paper Book` {name} is out")\n'
	assert review_a_system_term_py_module._file_rows(text, rel="till.py", term=_BOOK) == []


# A key in code is a string that holds only the word, and a `@Comment` may
# name the word.
def test_a_string_that_is_only_the_word_is_a_string() -> None:
	text = 'KEY = "book"\n# The word "book" is the key.\n'
	rows = review_a_system_term_py_module._file_rows(text, rel="till.py", term=_BOOK)
	assert [(row["line"], row["place"]) for row in rows] == [(1, "string"), (2, "quoted")]


# The shop writes the word as its code has it: in the backticks of a message and of a
# `@Comment`, as a key, as a flag and in a path.
def test_code_written_in_a_string_or_a_comment_is_listed() -> None:
	text = (
		'KEY = "book_count"\n'
		'SAID = f"`book` is out"\n'
		'RUN = ["--book", "shelf/book"]\n'
		"# `book` is the key, and `book_count` its count.\n"
	)
	rows = review_a_system_term_py_module._file_rows(text, rel="till.py", term=_BOOK)
	assert [(row["line"], row["place"]) for row in rows] == [
		(1, "name"), (2, "backticks"), (3, "name"), (3, "name"), (4, "backticks"), (4, "name"),
	]


# The shop's README writes the word in backticks, and its workflow is a file of no kind the
# `@Grove` knows.
@pytest.mark.parametrize(("rel", "text", "places"), [
	("README.md", "Run `book`.\n", ["backticks"]),
	("shop.yml", "on:\n  book: [open]\n", ["plain file"]),
	(".gitignore", "shelf/book/\n", ["name"]),
	("shop.json", '{"book_count": 1}\n', ["name"]),
])
def test_every_other_text_file_is_read(rel: str, text: str, places: list[str]) -> None:
	rows = review_a_system_term_py_module._file_rows(text, rel=rel, term=_BOOK)
	assert [row["place"] for row in rows] == places


# A package name in a lockfile is outside the review of the shop's wording.
@pytest.mark.parametrize("rel", ["package-lock.json", "requirements.lock"])
def test_a_lockfile_is_left_out(rel: str) -> None:
	text = "# Shelf\n\n---\n\n## Shelf\n\nOne book.\n"
	assert review_a_system_term_py_module._file_rows(text, rel=f"shop/{rel}", term=_BOOK) == []


# The System Term lists "book" in quote marks, on its own page.
def test_the_words_a_system_term_lists_are_not_mentions() -> None:
	rows = review_a_system_term_py_module._file_rows(
		_SYSTEM_TERM, rel=_FILED, term=_BOOK
	)
	assert rows == []


# A quoted term can still tell the reader what to do.
def test_only_the_search_list_is_skipped_in_an_entry() -> None:
	text = _SYSTEM_TERM + '\nPut the "book" on the shelf.\nBring the “tome”.\n'
	rows = review_a_system_term_py_module._file_rows(text, rel=_FILED, term=_BOOK)
	assert [(row["word"], row["place"]) for row in rows] == [("book", "quoted"), ("tome", "quoted")]


# _cut_batches
#
# Three folders hold two lines each, and a batch is to hold about three...

# No folder fits beside another, so each one is a batch of its own.
def test_a_folder_is_never_split_between_two_batches() -> None:
	rows = [
		{"path": f"{folder}/{name}.mdai", "line": 1}
		for folder in ("a", "b", "c")
		for name in ("one", "two")
	]
	batches = review_a_system_term_py_module._cut_batches(rows, target=3)
	assert [[row["path"].split("/")[0] for row in batch] for batch in batches] == [
		["a", "a"],
		["b", "b"],
		["c", "c"],
	]


# ---------------------------------------------------------------------------
# Integration Tests
# ---------------------------------------------------------------------------

# An `@Artifact` is the `@Grove`'s own, and is listed apart from tracked prose.
def test_a_mention_in_an_artifact_takes_artifact_as_its_place() -> None:
	text = "# Shop Chores\n\n---\n\n## Chores\n\nEach book is dusted.\n"
	rows = review_a_system_term_py_module._file_rows(
		text,
		rel="Subconcepts/Cultivar/Instances/Bookshop/Artifacts/Shop Chores/Shop Chores.mdai",
		term=_BOOK,
	)
	assert [row["place"] for row in rows] == ["artifact"]


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

_SHOP_ROOT = "Subconcepts/Cultivar/Instances/Bookshop"
_PAGE = f"{_SHOP_ROOT}/Bookshop.mdai"
_PAPER_BOOK = f"{_SHOP_ROOT}/Subconcepts/Paper Book"
_CODE = f"{_PAPER_BOOK}/Paper Book Py Module.py"
_TEST = f"{_PAPER_BOOK}/Paper Book Py Module Test.py"
_README = f"{_PAPER_BOOK}/README.md"

# Where the shop files its System Term, from the `@Grove` `@Folder - Root`.
_FILED = str(
	Path(__file__).resolve().parents[2].relative_to(py_bootstrap.GROVE_FOLDER_ROOT)
	/ "Instances"
	/ "Book as a System Term"
	/ "Book as a System Term.mdai"
)

_SYSTEM_TERM = (
	"# Book as a System Term\n"
	"\n"
	"---\n"
	"\n"
	"## Catch\n"
	"\n"
	'"book", "volume", "tome", "book club"\n'
	"\n"
	"---\n"
	"\n"
	"## `@Concept`s\n"
	"\n"
	"`@Paper Book`\n"
)

# The shop's own page.
_PAGE_TEXT = (
	"# Bookshop\n"
	"\n"
	"---\n"
	"\n"
	"## The Book Shelf\n"
	"\n"
	"Each book is priced at the till.\n"
	"A `@Paper Book` sits face out.\n"
	"The book club meets on Monday.\n"
	"A tome is a `book` too.\n"
	"One paper book is kept for each regular.\n"
	"\n"
	"```\n"
	"One volume per customer.\n"
	"```\n"
)

# Each file the shop has committed, with what it says.
_SHOP: dict[str, str] = {
	_FILED: _SYSTEM_TERM,
	_PAGE: _PAGE_TEXT,
	f"{_PAPER_BOOK}/Paper Book.mdai": "# Paper Book\n",
	f"{_SHOP_ROOT}/Subconcepts/Quire Ledger/Quire Ledger.mdai": (
		"# Quire Ledger\n"
		"\n"
		"---\n"
		"\n"
		"## The Quire Count\n"
		"\n"
		"Each quire is counted.\n"
	),
	_CODE: (
		"# Ring up each book.\n"
		"book_count = 0\n"
		'LABEL = "one book"\n'
	),
	_TEST: 'NAME = "a book"\n',
	_README: "Bring a book.\n",
}

_BOOK = system_term_py_module.SystemTerm(
	name="Book as a System Term",
	word="book",
	concepts=("Paper Book",),
	words=("book", "volume", "tome", "book club"),
	problems=(),
)


# The System Term as the copy of the `@Grove` holds it.
def _book() -> system_term_py_module.SystemTerm:
	return next(
		term
		for term in system_term_py_module.load_system_terms()
		if term.name == "Book as a System Term"
	)


# The line of the shop's page that begins with `opening`.
def _line(opening: str) -> int:
	return next(
		number
		for number, line in enumerate(_PAGE_TEXT.split("\n"), start=1)
		if line.startswith(opening)
	)


# Each row the shop's own files gave, in the order listed.
def _shop_rows(rows: list[dict]) -> list[tuple]:
	return [
		(row["path"], row["line"], row["place"], row["word"])
		for row in rows
		if row["path"].startswith(_SHOP_ROOT)
	]


# The shop as the Scenario tells it, committed in one copy of the `@Grove`. No
# test changes the copy.
@pytest.fixture(scope="module")
def shop(open_test_grove, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
	with open_test_grove(tmp_path_factory.mktemp("shop")) as grove:
		for path, text in _SHOP.items():
			(grove / path).parent.mkdir(parents=True, exist_ok=True)
			(grove / path).write_bytes(text.encode("utf-8"))
		version_control_py_module.commit_paths(["."], message="The shop opens", root=grove)
		yield grove


# Each mention of the shop's word, as `list_mentions` lists it.
@pytest.fixture(scope="module")
def the_rows(shop: Path) -> list[dict]:
	return review_a_system_term_py_module.list_mentions(_book())


# The review of the shop's word, with its prose cut into batches.
@pytest.fixture(scope="module")
def the_review(shop: Path) -> dict:
	return review_a_system_term_py_module.review(
		"book", places=["prose"], batch_target=40
	)


@pytest.fixture(scope="module")
def the_survey(shop: Path) -> dict:
	return review_a_system_term_py_module.survey(limit=100000)

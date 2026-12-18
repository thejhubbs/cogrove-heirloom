from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import pytest

import py_bootstrap

import mdai_file_py_module
import system_term_py_module
import version_control_py_module


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# A bookshop has settled the word "book". It catches "book", "volume", "tome"
# and "paperback", and the word means a Book or a Coloring Book. The shop
# allows "book club", writes "reserve" for booking a seat, and allows the
# sense of booking an appointment, which it wrote as a sentence. It watches
# "volume" and "tome", which a clerk writes now and then for a Book. It forbids
# "book" anywhere else. No line says more of "paperback".
#
# Each test below reads that one System Term, or a line of the shop's own
# writing held up against it. Staging, at the foot of this file, holds the
# System Term as the shop wrote it.


# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------

# The shop's System Term reads, and its word is found in a line.
def test_the_system_term_reads_and_finds_its_word() -> None:
	assert _words("Each book is priced at the till.") == [("book", "Forbids")]


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

# read_system_term
#
# We read the System Term the shop wrote...

# Its word comes from its name.
def test_the_word_is_taken_from_the_name() -> None:
	assert _BOOK.name == "Book as a System Term"
	assert _BOOK.word == "book"


# Each `@Concept` is read from the head of its line.
def test_each_concept_is_read_in_the_order_written() -> None:
	assert _BOOK.concepts == ("Book", "Coloring Book")


# Each `@Concept` has the name code gives it, an `@Mdai Heading` after its `@Concept`.
def test_each_concept_line_gives_the_name_code_writes_for_it() -> None:
	assert _BOOK.programmatic_names == ("book", "coloring_book")
	term = _read(_SYSTEM_TERM.replace(
		"`@Coloring Book`, where it is drawn in.\n",
		"`@Coloring Book`, where it is drawn in.\n`@Book - Rare Copy`, where it is kept behind glass.\n",
	))
	assert term.programmatic_names == ("book", "coloring_book", "book_rare_copy")


# Each word of the Catch takes the `@Mdai Body Section - Title` over the line that
# lists it, or stands Unresolved, and a phrase that holds one follows.
def test_each_caught_word_keeps_the_mdai_body_section_title_it_stands_under() -> None:
	assert _BOOK.words == (
		("book", "Forbids"),
		("volume", "Watches"),
		("tome", "Watches"),
		("paperback", "Unresolved"),
		("book club", "Allows"),
	)


# The sense about an appointment holds a quoted word, and is a sentence.
def test_a_sense_is_never_read_as_words() -> None:
	assert "book an appointment" not in dict(_BOOK.words)
	assert _BOOK.problems == ()


# "Reserve" is a wording to write, and holds no word of the Catch.
def test_a_wording_that_holds_no_caught_word_is_not_searched_for() -> None:
	assert "reserve" not in dict(_BOOK.words)


# A clerk lists "tome" under Forbids as well.
def test_a_word_under_two_mdai_body_section_titles_is_a_problem() -> None:
	term = _read(_SYSTEM_TERM.replace('"book"\n', '"book", "tome"\n'))
	assert term.problems == ('"tome" is listed under Watches and under Forbids',)


# A clerk takes "book" off the Catch.
def test_its_own_word_missing_from_the_catch_is_a_problem() -> None:
	term = _read(_SYSTEM_TERM.replace('"book", "volume"', '"volume"'))
	assert term.problems == (
		'"book" is missing from Catch',
		'"book" is listed under Forbids, and holds no word of Catch',
	)


# A clerk writes a sentence under the Catch.
def test_a_line_of_the_catch_that_is_no_line_of_words_is_a_problem() -> None:
	term = _read(_SYSTEM_TERM.replace('"paperback"\n', '"paperback"\nAny word for a book.\n'))
	assert term.problems == ("Catch holds a line that is no line of words: Any word for a book.",)


# A clerk forbids "hardcover", which nothing searches for.
def test_a_forbidden_word_the_catch_does_not_hold_is_a_problem() -> None:
	term = _read(_SYSTEM_TERM.replace('"book"\n', '"book", "hardcover"\n'))
	assert term.problems == ('"hardcover" is listed under Forbids, and holds no word of Catch',)


# load_system_terms
#
# We ask the Grove for each System Term it holds...

# The shop's is among them, read as it was written.
def test_a_system_term_filed_in_the_grove_is_loaded(shop: Path) -> None:
	loaded = {term.name: term for term in system_term_py_module.load_system_terms()}
	assert loaded["Book as a System Term"] == _BOOK


# may_mention
#
# We ask whether a page of the shop could hold the word at all...

# A word, its plural, and a word at the joint of a name each answer.
def test_a_word_a_plural_and_a_joint_of_a_name_answer() -> None:
	assert system_term_py_module.may_mention("Books sell.", terms=(_BOOK,))
	assert system_term_py_module.may_mention("shelfBookCount = 3", terms=(_BOOK,))


# A word written inside a longer word is no place the word stands.
def test_a_word_inside_a_longer_word_does_not_answer() -> None:
	assert not system_term_py_module.may_mention(
		"The customer keeps the bookkeeping.", terms=(_BOOK,)
	)


# A phrase that holds no word listed alone answers from its first word, since
# a backtick span between its words is blanked before the phrase is read.
def test_a_phrase_split_by_a_backtick_span_answers() -> None:
	term = system_term_py_module.SystemTerm(
		name="Book Club as a System Term",
		word="book club",
		concepts=(),
		words=(("book club", system_term_py_module.UNRESOLVED),),
		problems=(),
	)
	text = "# Notes\n\n---\n\n## Shelf\n\nThe book `Tuesday` club meets.\n"
	assert [mention.word for mention in system_term_py_module.mdai_mentions(text, terms=(term,))] == [
		"book club"
	]
	assert system_term_py_module.may_mention(text, terms=(term,))


# find_mentions
#
# We hold a line of the shop's writing up against the System Term...

# A word answers for its plural and its possessive, in any case.
def test_a_plural_a_possessive_and_a_capital_are_found() -> None:
	assert _words("Books sell. The book's spine. A BOOK.") == [("book", "Forbids")] * 3


# "Book club" is allowed, and holds the forbidden word.
def test_a_phrase_is_taken_before_the_word_inside_it() -> None:
	assert _words("The book club reads one book.") == [
		("book club", "Allows"),
		("book", "Forbids"),
	]


# A full stop, a comma or a hyphen after the word hides nothing.
def test_a_word_before_a_full_stop_or_a_hyphen_is_found() -> None:
	assert _words("Tested on this book. A book-wide rule, and a tome.") == [
		("book", "Forbids"),
		("book", "Forbids"),
		("tome", "Watches"),
	]


# No line says more of "paperback", so it stands Unresolved.
def test_a_word_only_the_catch_holds_is_found_unresolved() -> None:
	assert _words("A paperback is light.") == [("paperback", "Unresolved")]


# A longer name holds the letters and is another word.
@pytest.mark.parametrize("text", [
	"The bookshelf and a notebook.",
	"Marked @Book in the margin.",
	"Kept in shelf/book/ and book/shelf.",
	"Fill <book> in.",
	"Run it with --book.",
	"Saved as book.json.",
])
def test_a_word_inside_a_longer_name_is_left(text: str) -> None:
	assert _words(text) == []


# The shop writes about the word itself.
def test_a_word_between_quote_marks_is_marked_quoted() -> None:
	found = system_term_py_module.find_mentions(
		'The word "book" is ours. So is “tome”. A book is not.', terms=(_BOOK,)
	)
	assert [(mention.word, mention.quoted) for mention in found] == [
		("book", True),
		("tome", True),
		("book", False),
	]


# Code joins words its own way.
def test_a_name_in_code_holds_a_word_between_its_joints() -> None:
	found = system_term_py_module.find_mentions(
		"book_title = oldBook + BOOK_ROOT + bookCount",
		terms=(_BOOK,),
		in_names=True,
	)
	assert [mention.word for mention in found] == ["book"] * 4


# "Booking" and "notebook" are words of their own.
def test_a_name_in_code_that_only_holds_the_letters_is_left() -> None:
	found = system_term_py_module.find_mentions(
		"booking = notebook", terms=(_BOOK,), in_names=True
	)
	assert found == []


# "_BOOKSHELF" is a word of its own, and "BOOK_SHELF" holds the word between its joints.
def test_a_word_that_only_opens_a_constant_is_left() -> None:
	text = "_BOOKSHELF = BOOK_SHELF"
	found = system_term_py_module.find_mentions(text, terms=(_BOOK,), in_names=True)
	assert [text[mention.start:mention.end] for mention in found] == ["BOOK"]


# A name that holds "coloring_book" already says it means a Coloring Book, in any
# case and in the plural. "book_title" holds only "book", which a Book does not settle.
def test_a_name_that_holds_a_concept_of_the_term_is_no_mention() -> None:
	text = "coloring_book = ColoringBooks + order_coloring_book + COLORING_BOOK_PRICE + book_title"
	found = system_term_py_module.find_mentions(text, terms=(_BOOK,), in_names=True)
	assert [text[mention.start:mention.end] for mention in found] == ["book"]
	assert found[0].start == text.index("book_title")


# The words of a `@Concept` in another order, or apart, are no name of it.
def test_a_name_that_holds_the_words_of_a_concept_out_of_order_is_a_mention() -> None:
	text = "book_coloring = coloring_page_book"
	found = system_term_py_module.find_mentions(text, terms=(_BOOK,), in_names=True)
	assert [text[mention.start:mention.end] for mention in found] == ["book", "book"]


# In prose, "coloring book" is the words, and each is read.
def test_prose_that_holds_a_concept_of_the_term_is_a_mention() -> None:
	assert _words("A coloring book is on the counter.") == [("book", "Forbids")]


# mask_code_spans
#
# We take what is no prose out of a line...

# Each is turned to spaces, and the line keeps its length.
def test_what_is_no_prose_is_blanked_in_place() -> None:
	line = "A `book` and <code>book</code> and <book> and @Coloring Book stay out."
	masked = system_term_py_module.mask_code_spans(line)
	assert len(masked) == len(line)
	assert masked.split() == ["A", "and", "and", "and", "stay", "out."]


# mentions_beyond_prose
#
# We ask for each word of a line that its prose does not hold...

# A word alone in backticks is told from one inside a longer name, however that name is joined.
@pytest.mark.parametrize(("text", "places"), [
	("It is kept in `book` there.", ["backticks"]),
	("It is kept in <code>book</code> there.", ["backticks"]),
	("It is kept in `book_shelf` and `oldBook`.", ["name", "name"]),
	("The key book_shelf holds it.", ["name"]),
	("Kept in shelf/book/ and book/shelf.", ["name", "name"]),
	("Run it with --book.", ["name"]),
	("Fill <book> in, or <the book asked for>.", ["name", "name"]),
	("Saved as book.json.", ["name"]),
])
def test_a_word_alone_in_backticks_is_told_from_one_in_a_name(text: str, places: list[str]) -> None:
	assert [mention.place for mention in _beyond(text)] == places


# A `@Concept Reference` is how the shop means to write it, in backticks or bare.
@pytest.mark.parametrize("text", [
	"A `@Book - Spine` is sewn.",
	"A <code>@Book</code> is sewn.",
	"Marked @Coloring Book in the margin.",
])
def test_a_concept_reference_is_no_mention_beyond_prose(text: str) -> None:
	assert _beyond(text) == []


# What the prose holds is not given again.
def test_a_word_already_found_is_left() -> None:
	assert _beyond("Each book is priced at the till.") == []


# "BookTown" is one word where the shop writes prose, and a name where it writes code.
def test_a_capital_joins_two_words_in_code_alone() -> None:
	text = "We met at BookTown."
	assert _beyond(text) == []
	assert [mention.place for mention in _beyond(text, code=True)] == ["name"]
	assert [mention.place for mention in _beyond("We met at `BookTown`.")] == ["name"]


# mdai_mentions
#
# We read a page of the shop's notes...

# Each word is given the place it stands in, and the `@Mdai File Title` gives none.
def test_each_mention_is_given_its_place() -> None:
	found = [
		(mention.line, mention.place, mention.word)
		for mention in system_term_py_module.mdai_mentions(_NOTES, terms=(_BOOK,))
	]
	assert found == [
		(_line("## The Book Shelf"), "mdai heading", "book"),
		(_line("Each book is priced"), "prose", "book"),
		(_line("A tome is a"), "prose", "tome"),
		(_line("A tome is a"), "backticks", "book"),
		(_line("One volume per"), "fence", "volume"),
		(_line("[ The book the"), "mdai fence", "book"),
	]


# A `@Concept Reference` is how the shop means to write it.
def test_a_concept_reference_is_no_mention() -> None:
	found = system_term_py_module.mdai_mentions(
		"# Notes\n\n---\n\n## Shelf\n\nA `@Book` and a `@Coloring Book`.\n",
		terms=(_BOOK,),
	)
	assert found == []


# A clerk broke a long backtick span over two lines.
def test_a_backtick_span_that_wraps_a_line_is_one_span() -> None:
	text = "# Notes\n\n---\n\n## Shelf\n\nKeys are `{ \"shelf\",\n\"book\" }` here.\n"
	found = system_term_py_module.mdai_mentions(text, terms=(_BOOK,))
	assert [mention.place for mention in found] == ["backticks"]


# The shop writes about the word itself, in its prose.
def test_a_quoted_word_in_prose_takes_quoted_as_its_place() -> None:
	text = '# Notes\n\n---\n\n## Shelf\n\nThe word "book" is ours.\n'
	found = system_term_py_module.mdai_mentions(text, terms=(_BOOK,))
	assert [mention.place for mention in found] == ["quoted"]
	assert system_term_py_module.forbidden_mentions(text, terms=(_BOOK,)) == []


# A page that documents code holds its names in an `@Mdai Heading`, a fence and backticks. A name
# is Code, so `@Check for Forbidden Words` reports none of them.
def test_a_name_is_given_wherever_a_page_writes_it() -> None:
	text = (
		"# Notes\n\n---\n\n## book_count\n\nThe `book_count` of one shelf.\n\n"
		"```\nbook_count(\n\tshelf=<book_shelf>\n)\n```\n\n## BookShelf\n"
	)
	found = system_term_py_module.mdai_mentions(text, terms=(_BOOK,), in_names=True)
	assert [(mention.line, mention.place) for mention in found] == [
		(5, "name"), (7, "name"), (10, "name"), (11, "name"), (15, "name"),
	]
	assert system_term_py_module.mdai_mentions(text, terms=(_BOOK,)) == []
	assert system_term_py_module.forbidden_mentions(text, terms=(_BOOK,)) == []


# A backtick in a template's fence is no end to one in the prose around it.
def test_a_fence_and_the_prose_around_it_are_each_read_apart() -> None:
	text = "# Notes\n\n---\n\n## Shelf\n\n```mdai\nA `book` and `@Book`.\n```\n\nA `tome`.\n"
	found = system_term_py_module.mdai_mentions(text, terms=(_BOOK,), in_names=True)
	assert [(mention.line, mention.place, mention.word) for mention in found] == [
		(8, "backticks", "book"), (11, "backticks", "tome"),
	]


# The `@Mdai File Title` is the file's own name, and gives none.
def test_the_mdai_file_title_of_a_page_gives_no_name() -> None:
	text = "# book_count\n\n---\n\n## Shelf\n"
	assert system_term_py_module.mdai_mentions(text, terms=(_BOOK,), in_names=True) == []


# forbidden_mentions
#
# We ask what `@Check for Forbidden Words` would report on that page...

# The prose, the `@Mdai Body Section - Title` and the slot of a template: the backticks, the plain
# fence and the watched word stay out.
def test_a_forbidden_word_in_prose_is_reported_wherever_the_prose_stands() -> None:
	found = system_term_py_module.forbidden_mentions(_NOTES, terms=(_BOOK,))
	assert [(mention.line, mention.word) for mention in found] == [
		(_line("## The Book Shelf"), "book"),
		(_line("Each book is priced"), "book"),
		(_line("[ The book the"), "book"),
	]


# The shop documents a `@Function`, and an `@Mdai Body Section - Title` there is a name in code.
@pytest.mark.parametrize("mdai_heading", ["book", "book_shelf", "BOOK", "old-book", "bookShelf"])
def test_an_mdai_heading_that_is_a_name_in_code_is_code(mdai_heading: str) -> None:
	text = f"# Notes\n\n---\n\n## {mdai_heading}\n"
	found = system_term_py_module.mdai_mentions(text, terms=(_BOOK,))
	assert {mention.place for mention in found} <= {"name"}
	assert system_term_py_module.forbidden_mentions(text, terms=(_BOOK,)) == []


# The shop documents its Python, and each entry of the `@Executable Module Wrapper` names an
# export: its class Book is Code. The same `@Mdai Heading` on another page is prose.
@pytest.mark.parametrize(("mdai_file_title", "lines"), [("Shelf Py Module Wrapper", [7]), ("Shelf Skill Wrapper", [5, 7])])
def test_an_entry_of_a_module_wrapper_is_a_name_in_code(mdai_file_title: str, lines: list[int]) -> None:
	text = f"# {mdai_file_title}\n\n---\n\n## Book\n\nEach book is priced at the till.\n"
	found = system_term_py_module.forbidden_mentions(text, terms=(_BOOK,))
	assert [mention.line for mention in found] == lines


# A `@Function` of that Wrapper returns a Book, and the Type its entry gives is Code.
def test_the_type_a_wrapper_gives_is_code() -> None:
	text = "# Shelf Py Module Wrapper\n\n---\n\n## find\n\n### Returns\n\n#### Type\n\nBook\n"
	assert system_term_py_module.forbidden_mentions(text, terms=(_BOOK,)) == []
	assert [
		mention.place for mention in system_term_py_module.mdai_mentions(text, terms=(_BOOK,))
	] == ["name"]


# An `@Mdai Heading` in lower case that holds a space is no name.
def test_an_mdai_heading_of_several_words_is_prose() -> None:
	text = "# Notes\n\n---\n\n## book shelf\n"
	assert len(system_term_py_module.forbidden_mentions(text, terms=(_BOOK,))) == 1


# A template writes a key and the slot after it, and the `@Mdai File Title` of its own content.
def test_a_key_and_an_mdai_file_title_in_a_template_are_names() -> None:
	text = "# Notes\n\n---\n\n## Format\n\n```mdai\n# [ Name ] Book\n\nbook [ a price ]\n```\n"
	assert system_term_py_module.forbidden_mentions(text, terms=(_BOOK,)) == []
	assert [
		mention.place for mention in system_term_py_module.mdai_mentions(text, terms=(_BOOK,))
	] == ["name"]


# The word is declared where a term names the `@Mdai Heading` as its `@Concept`, and nowhere else.
def test_an_mdai_heading_a_term_names_as_its_concept_declares_the_word() -> None:
	term = replace(_BOOK, declared=(("Shelf", "Rare Book"),))
	for mdai_file_title, reported in (("Shelf", 0), ("Counter", 1)):
		text = f"# {mdai_file_title}\n\n---\n\n## Rare Book\n"
		assert len(system_term_py_module.forbidden_mentions(text, terms=(term,))) == reported


# ---------------------------------------------------------------------------
# Private Unit Tests
# ---------------------------------------------------------------------------

# Each internal is reached by a case above.


# ---------------------------------------------------------------------------
# Integration Tests
# ---------------------------------------------------------------------------

# `@System Term Py Module` claims no support for another `@Concept`.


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
	'"book", "volume", "tome", "paperback"\n'
	"\n"
	"---\n"
	"\n"
	"## `@Concept`s\n"
	"\n"
	"`@Book`, where it is bound.\n"
	"`@Coloring Book`, where it is drawn in.\n"
	"\n"
	"---\n"
	"\n"
	"## Allows\n"
	"\n"
	'"book club"\n'
	'"reserve"\n'
	'To "book an appointment".\n'
	"\n"
	"---\n"
	"\n"
	"## Watches\n"
	"\n"
	'"volume", "tome"\n'
	"\n"
	"---\n"
	"\n"
	"## Forbids\n"
	"\n"
	'"book"\n'
)

# A page of the shop's notes, which holds the word in each place.
_NOTES = (
	"# Book Notes\n"
	"\n"
	"---\n"
	"\n"
	"## The Book Shelf\n"
	"\n"
	"Each book is priced at the till.\n"
	"A tome is a `book` too.\n"
	"\n"
	"```\n"
	"One volume per customer.\n"
	"```\n"
	"\n"
	"```mdai\n"
	"[ The book the customer asked for. ]\n"
	"```\n"
)

# Where the shop files its System Term, from the `@Grove` `@Folder - Root`.
_FILED = (
	Path(__file__).resolve().parent.relative_to(py_bootstrap.GROVE_FOLDER_ROOT)
	/ "Instances"
	/ "Book as a System Term"
	/ "Book as a System Term.mdai"
)


def _read(text: str) -> system_term_py_module.SystemTerm:
	return system_term_py_module.read_system_term(
		mdai_file_py_module.MdaiFile.from_text(text)
	)


_BOOK = _read(_SYSTEM_TERM)


# Each word found in a line, with the `@Mdai Body Section - Title` it stands under.
def _words(text: str) -> list[tuple[str, str]]:
	return [
		(mention.word, mention.bucket)
		for mention in system_term_py_module.find_mentions(text, terms=(_BOOK,))
	]


# Each word of a line that its prose does not hold.
def _beyond(text: str, *, code: bool = False) -> list[system_term_py_module.Mention]:
	return system_term_py_module.mentions_beyond_prose(
		text,
		terms=(_BOOK,),
		found=system_term_py_module.find_mentions(
			system_term_py_module.mask_code_spans(text), terms=(_BOOK,)
		),
		code=code,
	)


# The line of the notes that begins with `opening`.
def _line(opening: str) -> int:
	return next(
		number
		for number, line in enumerate(_NOTES.split("\n"), start=1)
		if line.startswith(opening)
	)


# The System Term filed in one copy of the `@Grove` and committed there. No
# test changes the copy.
@pytest.fixture(scope="module")
def shop(open_test_grove, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
	with open_test_grove(tmp_path_factory.mktemp("shop")) as grove:
		path = grove / _FILED
		path.parent.mkdir(parents=True, exist_ok=True)
		path.write_bytes(_SYSTEM_TERM.encode("utf-8"))
		version_control_py_module.run_git("add", "-A", root=grove)
		version_control_py_module.run_git("commit", "-q", "-m", "The shop settles a word", root=grove)
		yield grove

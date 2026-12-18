import mdai_file_py_module
import mdai_linter_py_module
import system_term_py_module


_BOOK = system_term_py_module.SystemTerm(
	name="Book as a System Term",
	word="book",
	concepts=("Book",),
	words=(("book", "Forbids"), ("tome", "Watches"), ("book club", "Allows")),
	problems=('"tome" is listed under Watches and under Forbids',),
)


def test_a_misplaced_word_is_an_error_on_the_file_of_its_system_term() -> None:
	system_probe_record = {"mdai_file_title": "Book as a System Term", "parent_concept": "System Term"}
	findings = mdai_linter_py_module._system_term_findings(system_probe_record, terms=(_BOOK,))
	assert [(finding["code"], finding["severity"], finding["message"]) for finding in findings] == [
		("system-term-word-misplaced", "error", '"tome" is listed under Watches and under Forbids'),
	]
	other = {"mdai_file_title": "Notes", "parent_concept": "Concept"}
	assert mdai_linter_py_module._system_term_findings(other, terms=(_BOOK,)) == []


def _grove_version_control_context() -> mdai_file_py_module.MdaiResolutionContext:
	path = mdai_file_py_module.MdaiFile.from_stem("Grove Version Control").path
	return mdai_file_py_module.MdaiResolutionContext(
		stems=frozenset({"Grove Version Control"}),
		stem_paths={"Grove Version Control": (path,)},
	)


def _findings(text: str, *, rel: str) -> list[dict]:
	return mdai_linter_py_module._code_concept_reference_findings(
		text, rel=rel, context=_grove_version_control_context()
	)


def _codes(text: str, *, rel: str) -> list[str]:
	return [finding["code"] for finding in _findings(text, rel=rel)]


def test_an_unknown_backtick_name_in_a_comment_is_broken() -> None:
	assert _codes("# `@Not A Real Concept`\n", rel="sample.py") == ["concept-reference-broken"]


def test_decorators_and_a_bare_mention_are_quiet() -> None:
	text = (
		"@dataclass\n"
		"@pytest.fixture()\n"
		"def f():\n"
		"    return 1\n"
		"# see @Grove Version Control\n"
	)
	assert _codes(text, rel="sample.py") == []


def test_an_unknown_name_in_a_string_depends_on_the_test_suffix() -> None:
	text = "note = \"`@Not A Real Concept`\"\n"
	assert _codes(text, rel="sample.py") == ["concept-reference-broken"]
	assert _codes(text, rel="sample Test.py") == []
	assert _codes("# `@Not A Real Concept`\n", rel="sample Test.py") == ["concept-reference-broken"]


def test_an_fstring_concept_reference_is_quiet_in_a_test_file() -> None:
	text = "note = f\"see `@Not A Real Concept` {1}\"\n"
	assert _codes(text, rel="sample Test.py") == []
	assert _codes(text, rel="sample.py") == ["concept-reference-broken"]


def test_a_placeholder_around_a_real_stem_is_flagged() -> None:
	assert _codes("# `@<Grove Version Control>`\n", rel="sample.py") == ["concept-reference-placeholder-stem"]
	assert _codes("# `@<Concept Name>`\n", rel="sample.py") == []


def test_a_wrapped_comment_is_spans_lines_and_not_a_missing_mdai_heading() -> None:
	findings = _findings(
		"# per `@Grove Version Control - Targeted Writeset\n# Contract`\n",
		rel="sample.py",
	)
	assert [finding["code"] for finding in findings] == ["concept-reference-spans-lines"]
	assert findings[0]["start_line"] == 1
	assert findings[0]["end_line"] == 2


def test_an_existing_mdai_heading_is_quiet_and_a_missing_one_is_reported() -> None:
	assert _codes("# `@Grove Version Control - Assets Table`\n", rel="sample.py") == []
	assert _codes(
		"# `@Grove Version Control - No Such Heading`\n",
		rel="sample.py",
	) == ["concept-reference-heading-missing"]


def test_a_typescript_test_drops_strings_and_templates_and_keeps_comments() -> None:
	assert _codes("// `@Not A Real Concept`\n", rel="Foo Test.ts") == ["concept-reference-broken"]
	assert _codes(
		"const s = \"`@Not A Real Concept`\";\n",
		rel="Foo Test.ts",
	) == []
	assert _codes(
		"const s = `see \\`@Not A Real Concept\\``;\n",
		rel="Foo Test.ts",
	) == []
	assert _codes(
		"const s = \"`@Not A Real Concept`\";\n",
		rel="Foo.ts",
	) == ["concept-reference-broken"]


def test_a_typescript_regular_expression_is_skipped_and_a_division_is_not_one() -> None:
	assert _codes(
		"const tick = /`/;\n// `@Not A Real Concept`\n",
		rel="Foo Test.ts",
	) == ["concept-reference-broken"]
	assert _codes(
		"const half = total / 2 + \"`@Not A Real Concept`\" + 1 / 2;\n",
		rel="Foo Test.ts",
	) == []

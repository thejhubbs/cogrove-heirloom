import ast
import hashlib
import importlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

import py_bootstrap
import mdai_element_py_module
import mdai_file_py_module

# The document core is public, so these bind to
# the one public import that now carries the whole supported surface. The
# local aliases stay because the laws below read as laws, not as import
# paths.
_Document = mdai_file_py_module.MdaiFile
_MdaiHeadingNode = mdai_file_py_module.MdaiHeadingNode
_TextBlock = mdai_file_py_module.MdaiTextBlock
_SourceSpan = mdai_file_py_module.MdaiSourceSpan
_NotFound = mdai_file_py_module.MdaiNotFoundError
_Ambiguous = mdai_file_py_module.MdaiAmbiguousAddressError
_Detached = mdai_file_py_module.MdaiDetachedError
_Ownership = mdai_file_py_module.MdaiOwnershipError
_ResolutionAbsent = mdai_file_py_module.MdaiResolutionAbsentError
_ResolutionCollision = mdai_file_py_module.MdaiResolutionCollisionError
_WriteConflict = mdai_file_py_module.MdaiWriteConflictError

# The `@Mdai Table` door on the same object.
_MdaiTable = mdai_file_py_module.MdaiTable
_Row = mdai_file_py_module.MdaiRow
_Column = mdai_file_py_module.MdaiColumnValue
_MdaiTableFinding = mdai_file_py_module.MdaiFinding
_scan_mdai_table_format = mdai_file_py_module._scan_mdai_table_format

# The judgment doors on the same object: `doc.lint(context=...)`, the
# injected `MdaiResolutionContext`, and the `read_concept_reference` scalar
# door.
_Finding = mdai_file_py_module.MdaiFinding
_ResolutionContext = mdai_file_py_module.MdaiResolutionContext
_build_resolution_context_from_probe = _ResolutionContext.from_system_probe_records

_CONFORMING = {
	"empty document": "# Title\n\n---\n",
	"definition only": "# Title\n\nOne line of definition.\n\n---\n",
	"no lint": "# Title\n\n---\n\n<!-- mdai-no-lint -->\n",
	"no lint then mdai body section": (
		"# Title\n\n---\n\n<!-- mdai-no-lint -->\n\n---\n\n## Body\n\nprose\n"
	),
	"one mdai body section": "# Title\n\n---\n\n## Body\n\nprose\n",
	"nested mdai headings": (
		"# Title\n\n---\n\n## Body\n\nprose\n\n### Deeper\n\nmore\n"
	),
	"two mdai body sections": (
		"# Title\n\ndef\n\n---\n\n## One\n\na\n\n---\n\n## Two\n\nb\n"
	),
	"skipped level": "# Title\n\n---\n\n## Body\n\n#### Fourth\n\nvalue\n",
	"fenced block": (
		"# Title\n\n---\n\n## Body\n\n```\n## Fenced\n---\n```\n"
	),
	"hash inside mdai heading": "# Title\n\n---\n\n## Begin `## Passes`\n\nbody\n",
}

_MALFORMED = {
	"nothing": "",
	"blank lines only": "\n\n\n",
	"no h1": "just prose\n\n## Section\n\nbody\n",
	"extra h1": "# One\n\n# Two\n\n---\n\n## Section\n",
	"missing boundary": "# Alpha\n\ndef\n\n## Beta\n\nbody\n",
	"missing separator": "# Alpha\n\n---\n\n## One\n\na\n## Two\n\nb\n",
	"duplicate mdai headings": (
		"# Alpha\n\n---\n\n## Same\n\na\n\n---\n\n## Same\n\nb\n"
	),
	"case only duplicates": (
		"# Alpha\n\n---\n\n## Same\n\na\n\n---\n\n## SAME\n\nb\n"
	),
	"empty mdai heading": "# Alpha\n\n---\n\n## \n\nbody\n",
	"unsupported h7": "# Alpha\n\n---\n\n## One\n\n####### Too Deep\n\nbody\n",
	"h1 in body": "# Alpha\n\n---\n\n## One\n\n# Second H1\n\nafter\n",
	"unterminated fence": "# Alpha\n\n---\n\n## One\n\n```\nopen forever\n## nope\n",
	"orphan mdai heading": (
		"# Alpha\n\n---\n\n### Orphan\n\nbody\n\n---\n\n## Real\n\nr\n"
	),
	"crlf endings": "# Alpha\r\n\r\n---\r\n\r\n## One\r\n\r\nbody\r\n",
	"byte order mark": "\ufeff# Alpha\n\n---\n",
	"no final newline": "# Alpha\n\n---\n\n## One\n\nbody",
	"surplus final newlines": "# Alpha\n\n---\n\n## One\n\nbody\n\n\n\n",
	"multiline definition": "# Alpha\n\nline one\nline two\n\n---\n\n## One\n",
	"whitespace only line": "# Alpha\n\n---\n\n## One\n\nbody\n   \nmore\n",
	"blank run": "# Alpha\n\n\n\n---\n\n\n## One\n\n\n\nbody\n",
	"domain divider": "# Alpha\n\n---\n\n## One\n\nbefore\n---\nafter\n",
	"leading blank line": "\n# Alpha\n\n---\n",
	"leading prose": "# Title\n\n---\n\nuntitled prose\n\n---\n\n## Body\n\nb\n",
	"pure garbage": "x\n---\ny\n# z\n## \n#### deep\n```\n",
}


def _blank_runs_outside_fences(text: str) -> list[int]:
	runs: list[int] = []
	in_fence = False
	blanks = 0
	for line in text.splitlines():
		if line.startswith("```"):
			in_fence = not in_fence
			blanks = 0
			continue
		if in_fence:
			continue
		if line.strip():
			blanks = 0
			continue
		blanks += 1
		if blanks > 1:
			runs.append(blanks)
	return runs


def _tree_summary(document: _Document) -> list[object]:
	def walk(node: _MdaiHeadingNode) -> list[object]:
		return [node.level, node.mdai_heading, list(node.mdai_heading_body_text_lines), [walk(c) for c in node.mdai_headings]]

	return [
		document.mdai_file_title,
		document.definition,
		document.no_lint,
		[
			walk(block) if isinstance(block, _MdaiHeadingNode) else list(block.lines)
			for block in document.blocks
		],
	]


def _four_section_document() -> _Document:
	return _Document.from_text(
		"# Alpha\n\n---\n\n## One\n\nx\n\n---\n\n## Two\n\ny\n"
	)


# --- Totality ----------------------------------------------------------------


@pytest.mark.parametrize("label", sorted(_MALFORMED))
def test_arbitrary_text_never_raises_a_structural_exception(label: str) -> None:
	document = _Document.from_text(_MALFORMED[label])
	assert isinstance(document.render(), str)
	assert isinstance(document.blocks, tuple)


def test_missing_file_still_raises(tmp_path: Path) -> None:
	with pytest.raises(FileNotFoundError):
		_Document.from_path(tmp_path / "absent.mdai")


def test_invalid_utf8_still_raises(tmp_path: Path) -> None:
	target = tmp_path / "broken.mdai"
	target.write_bytes(b"# Alpha\n\n---\n\n## One\n\n\xff\xfe\n")
	with pytest.raises(UnicodeDecodeError):
		_Document.from_path(target)


def test_from_stem_resolves_a_tracked_stem() -> None:
	document = _Document.from_stem("Mdai File File Template")
	assert document.mdai_file_title == "Mdai File File Template"
	assert document.path is not None
	assert document.path.name == "Mdai File File Template.mdai"


def _key_block_document() -> _Document:
	return _Document.from_text(
		"# Alpha\n\n---\n\n## Shelf\n\nname fiction\n  sort   author  \n\nsort title\nbare\n\n"
		"### Lamp\n\nwatts 40\n"
	)


def test_key_block_reads_each_key_line_in_order() -> None:
	key_lines = _key_block_document().key_block("Shelf")
	assert key_lines == (
		mdai_file_py_module.MdaiKeyLine(key="name", value="fiction"),
		mdai_file_py_module.MdaiKeyLine(key="sort", value="author"),
		mdai_file_py_module.MdaiKeyLine(key="sort", value="title"),
		mdai_file_py_module.MdaiKeyLine(key="bare", value=""),
	)


def test_key_block_walks_a_path_and_a_node_reads_its_own() -> None:
	document = _key_block_document()
	lamp = (mdai_file_py_module.MdaiKeyLine(key="watts", value="40"),)
	assert document.key_block("Shelf", "Lamp") == lamp
	shelf = document.get_mdai_heading("Shelf")
	assert shelf.key_block("Lamp") == lamp
	assert shelf.get_mdai_heading("Lamp").key_block() == lamp


def test_key_block_absence_follows_required() -> None:
	document = _key_block_document()
	assert document.key_block("Absent", required=False) is None
	with pytest.raises(_NotFound):
		document.key_block("Absent")
	with pytest.raises(ValueError):
		document.key_block()
	assert _Document.from_text("# Alpha\n\n---\n\n## Empty\n").key_block("Empty") == ()


def test_from_stem_raises_a_typed_error_on_absence() -> None:
	with pytest.raises(_ResolutionAbsent):
		_Document.from_stem("No Such Mdai Stem 4718")


def test_from_stem_raises_a_typed_error_on_collision(
	monkeypatch: pytest.MonkeyPatch,
) -> None:
	py_lib_py_module = importlib.import_module("py_lib_py_module")

	def two_matches(name: str | None = None) -> list[str]:
		return ["A/Ambiguous Stem.mdai", "B/Ambiguous Stem.mdai"]

	monkeypatch.setattr(py_lib_py_module, "git_listed_paths", two_matches)
	with pytest.raises(_ResolutionCollision):
		_Document.from_stem("Ambiguous Stem")


# --- Losslessness ------------------------------------------------------------


@pytest.mark.parametrize("label", sorted(_MALFORMED))
def test_malformed_input_keeps_every_meaningful_line(label: str) -> None:
	source = _MALFORMED[label].replace("\r\n", "\n").lstrip("\ufeff")
	rendered = _Document.from_text(source).render()
	for line in source.splitlines():
		if line.strip():
			assert line.strip() in rendered


def test_h1_lines_in_the_body_keep_the_blank_between_them() -> None:
	context = _ResolutionContext(stems=frozenset())
	for source in (
		"# Alpha\n\n---\n\n## One\n\n# First\n\n# Second\n\nafter\n",
		"# Alpha\n\n---\n\n# First\n\n# Second\n\n---\n\n## One\n\nbody\n",
	):
		document = _Document.from_text(source)
		assert document.render() == source
		assert all(f.code != "non-canonical-form" for f in document.lint(context=context))


def test_unsupported_depths_survive_as_body_text() -> None:
	deep = _Document.from_text(_MALFORMED["unsupported h7"])
	one = deep.get_mdai_heading("One")
	assert "####### Too Deep" in one.mdai_heading_body_text_lines
	assert one.mdai_headings == ()

	stray = _Document.from_text(_MALFORMED["h1 in body"])
	assert "# Second H1" in stray.get_mdai_heading("One").mdai_heading_body_text_lines
	assert stray.mdai_file_title == "Alpha"


def test_empty_mdai_heading_is_positional_and_never_addressable() -> None:
	document = _Document.from_text(_MALFORMED["empty mdai heading"])
	assert [mdai_body_section.mdai_heading for mdai_body_section in document.mdai_body_sections] == [""]
	assert document.mdai_body_sections[0].mdai_heading_body_text_lines == ("body",)
	with pytest.raises(ValueError):
		document.get_mdai_heading("")


def test_multiline_definition_source_stays_in_the_lossless_stream() -> None:
	document = _Document.from_text(_MALFORMED["multiline definition"])
	assert document.definition is None
	assert document._mdai_preamble_extra == (("line one", "line two"),)
	assert "line one\nline two" in document.render()


# --- Canonical bytes ---------------------------------------------------------


def test_empty_no_definition_document_is_exactly_the_contract_shape() -> None:
	assert _Document.create(mdai_file_title="Title").render() == "# Title\n\n---\n"


def test_definition_lands_between_the_h1_and_the_boundary() -> None:
	document = _Document.create(mdai_file_title="Title", definition="A definition.")
	assert document.render() == "# Title\n\nA definition.\n\n---\n"


def test_no_lint_directive_follows_the_boundary() -> None:
	document = _Document.create(mdai_file_title="Title", no_lint=True)
	assert document.render() == "# Title\n\n---\n\n<!-- mdai-no-lint -->\n"
	document.append_mdai_heading("Body", mdai_heading_body="prose")
	assert document.render() == (
		"# Title\n\n---\n\n<!-- mdai-no-lint -->\n\n---\n\n## Body\n\nprose\n"
	)


@pytest.mark.parametrize("label", sorted(_MALFORMED))
def test_render_is_utf8_without_bom_lf_only_and_one_final_newline(
	label: str,
) -> None:
	rendered = _Document.from_text(_MALFORMED[label]).render()
	encoded = rendered.encode("utf-8")
	assert not encoded.startswith(b"\xef\xbb\xbf")
	assert b"\r" not in encoded
	assert encoded.endswith(b"\n")
	assert not encoded.endswith(b"\n\n")


@pytest.mark.parametrize("label", sorted(_MALFORMED))
def test_render_keeps_the_single_blank_rhythm_outside_fences(label: str) -> None:
	rendered = _Document.from_text(_MALFORMED[label]).render()
	assert _blank_runs_outside_fences(rendered) == []


def test_crlf_source_renders_lf_only() -> None:
	document = _Document.from_text(_MALFORMED["crlf endings"])
	assert document.render() == "# Alpha\n\n---\n\n## One\n\nbody\n"


def test_the_mdai_preamble_boundary_doubles_as_the_first_h2_separator() -> None:
	source = "# Alpha\n\n---\n\n## Body\n\nb\n"
	document = _Document.from_text(source)
	assert document.render() == source
	assert document.get_mdai_heading("Body").mdai_heading_body_text == "b"


def test_mdai_headings_authored_without_a_blank_line_gain_the_rhythm() -> None:
	source = "# Alpha\n\n---\n\n## Identity\n### Name\nvalue\n"
	assert _Document.from_text(source).render() == (
		"# Alpha\n\n---\n\n## Identity\n\n### Name\n\nvalue\n"
	)


def test_a_fenced_blank_run_is_preserved_verbatim() -> None:
	source = "# Alpha\n\n---\n\n## One\n\n```\na\n\n\nb\n```\n"
	assert _Document.from_text(source).render() == source


# --- Render laws -------------------------------------------------------------


@pytest.mark.parametrize("label", sorted(_CONFORMING))
def test_conforming_identity(label: str) -> None:
	source = _CONFORMING[label]
	assert _Document.from_text(source).render() == source


@pytest.mark.parametrize("label", sorted(_MALFORMED))
def test_general_fixed_point(label: str) -> None:
	canonical = _Document.from_text(_MALFORMED[label]).render()
	assert _Document.from_text(canonical).render() == canonical


def test_structural_stability_after_every_mutation_kind() -> None:
	document = _Document.from_text(
		"# Alpha\n\ndef\n\n---\n\n## One\n\nx\n\n### Kid\n\nk\n\n---\n"
		"## Two\n\ny\n"
	)
	mutations = [
		lambda: document.append_mdai_heading("Appended", mdai_heading_body="a"),
		lambda: document.insert_mdai_heading("Inserted", mdai_heading_body="i", before="Two"),
		lambda: document.replace_mdai_heading("One", mdai_heading_body="replaced"),
		lambda: document.upsert_mdai_heading("Two", mdai_heading_body="upserted"),
		lambda: document.upsert_mdai_heading("Fresh", mdai_heading_body="new", before="One"),
		lambda: document.get_mdai_heading("Appended").append_mdai_heading("Child", mdai_heading_body="c"),
		lambda: document.get_mdai_heading("Appended").set_mdai_heading_body("body only"),
		lambda: setattr(document.get_mdai_heading("Fresh"), "mdai_heading", "Renamed"),
		lambda: document.remove_mdai_heading("Inserted"),
		lambda: setattr(document, "definition", "new definition"),
		lambda: setattr(document, "no_lint", True),
		lambda: document.set_mdai_body("## Rebuilt\n\nfrom scratch"),
	]
	for mutate in mutations:
		mutate()
		rendered = document.render()
		reparsed = _Document.from_text(rendered)
		assert _tree_summary(reparsed) == _tree_summary(document)
		assert reparsed.render() == rendered


def test_address_segments_are_parent_child_edges_across_skipped_levels() -> None:
	document = _Document.from_text(_CONFORMING["skipped level"])
	fourth = document.get_mdai_heading("Body", "Fourth")
	assert fourth.level == 4
	assert fourth.mdai_heading_body_text == "value"
	assert document.get_mdai_heading("Body").mdai_headings[0] is fourth
	with pytest.raises(_NotFound):
		document.get_mdai_heading("Body", "Third", "Fourth")


def test_required_address_raises_and_optional_returns_none() -> None:
	document = _four_section_document()
	with pytest.raises(_NotFound):
		document.get_mdai_heading("Absent")
	assert document.get_mdai_heading("Absent", required=False) is None
	assert document.get_mdai_heading("One", "Absent", required=False) is None


@pytest.mark.parametrize("required", [True, False])
def test_ambiguous_address_always_raises(required: bool) -> None:
	document = _Document.from_text(_MALFORMED["case only duplicates"])
	with pytest.raises(_Ambiguous):
		document.get_mdai_heading("same", required=required)


def test_addresses_normalize_case_and_surrounding_whitespace() -> None:
	document = _four_section_document()
	assert document.get_mdai_heading("  oNe  ") is document.get_mdai_heading("One")


def test_a_concept_reference_in_an_mdai_heading_is_addressed_by_its_name() -> None:
	document = _Document.from_text(
		"# Alpha\n\n---\n\n## `@Coloring Book`\n\nwhole\n\n"
		"---\n\n## Ground with `@Coloring Book`\n\ninside\n"
	)
	whole = document.get_mdai_heading("Coloring Book")
	assert whole.mdai_heading_body_text == "whole"
	assert document.get_mdai_heading("`@Coloring Book`") is whole
	assert document.get_mdai_heading("ground with coloring book").mdai_heading_body_text == "inside"


def test_an_mdai_heading_keeps_backticked_text_that_is_no_concept_reference() -> None:
	document = _Document.from_text("# Alpha\n\n---\n\n## `--facet`\n\nx\n")
	assert document.get_mdai_heading("--facet", required=False) is None
	assert document.get_mdai_heading("`--facet`").mdai_heading_body_text == "x"


def test_a_concept_reference_in_an_mdai_heading_and_its_bare_name_are_ambiguous_siblings() -> None:
	document = _Document.from_text(
		"# Alpha\n\n---\n\n## Body\n\n### `@Book`\n\na\n\n"
		"### Book\n\nb\n"
	)
	with pytest.raises(_Ambiguous):
		document.get_mdai_heading("Body", "Book")
	findings = document.lint(
		context=_ResolutionContext(stems=frozenset({"Book"}))
	)
	assert [f.code for f in findings] == ["heading-duplicate"]


def test_blank_address_segments_are_invalid() -> None:
	document = _four_section_document()
	for segment in ["", "   ", "\t"]:
		with pytest.raises(ValueError):
			document.get_mdai_heading(segment)
	with pytest.raises(ValueError):
		document.get_mdai_heading()


def test_an_mdai_heading_in_a_body_must_be_deeper_than_its_owner() -> None:
	document = _four_section_document()
	one = document.get_mdai_heading("One")
	with pytest.raises(ValueError):
		one.set_mdai_heading_body("## Sibling Level")
	with pytest.raises(ValueError):
		one.set_mdai_heading_body("# Above")
	one.set_mdai_heading_body("### Deeper\n\nfine")
	assert [child.mdai_heading for child in one.mdai_headings] == ["Deeper"]


def test_body_input_rejects_unterminated_fences() -> None:
	document = _four_section_document()
	one = document.get_mdai_heading("One")
	with pytest.raises(ValueError):
		one.set_mdai_heading_body("```\nnever closed")


def test_body_input_keeps_an_h7_line_as_text() -> None:
	document = _four_section_document()
	one = document.get_mdai_heading("One")
	one.set_mdai_heading_body("####### Too Deep")
	assert one.mdai_heading_body_text_lines == ("####### Too Deep",)
	assert one.mdai_headings == ()


def test_a_structural_separator_cannot_escape_its_owner() -> None:
	document = _four_section_document()
	with pytest.raises(ValueError):
		document.get_mdai_heading("One").set_mdai_heading_body("body\n\n---\n\n## Escapee")


def test_append_mdai_heading_on_h6_raises() -> None:
	document = _Document.from_text(
		"# Alpha\n\n---\n\n## Two\n\n### Three\n\n#### Four\n\n##### Five\n\n"
		"###### Six\n"
	)
	sixth = document.get_mdai_heading("Two", "Three", "Four", "Five", "Six")
	assert sixth.level == 6
	with pytest.raises(ValueError):
		sixth.append_mdai_heading("Seven")


def test_a_written_mdai_heading_rejects_invalid_shapes() -> None:
	document = _four_section_document()
	for mdai_heading in ["", "   ", "Has - Delimiter", "one", "ONE"]:
		with pytest.raises(ValueError):
			document.append_mdai_heading(mdai_heading)
	with pytest.raises(ValueError):
		document.get_mdai_heading("One").mdai_heading = "  "
	with pytest.raises(ValueError):
		document.get_mdai_heading("One").mdai_heading = "Two"


def test_set_mdai_body_takes_the_mdai_body_only() -> None:
	document = _four_section_document()
	with pytest.raises(ValueError):
		document.set_mdai_body("# An H1")
	with pytest.raises(ValueError):
		document.set_mdai_body("prose first\n\n## Rebuilt\n\nbody")
	with pytest.raises(ValueError):
		document.set_mdai_body("### Too Deep\n\nbody\n\n---\n\n## Rebuilt\n\nbody")
	assert [mdai_body_section.mdai_heading for mdai_body_section in document.mdai_body_sections] == ["One", "Two"]
	document.set_mdai_body("## Rebuilt\n\nbody")
	assert [type(block) for block in document.blocks] == [_MdaiHeadingNode]
	assert document.mdai_file_title == "Alpha"


def test_a_failed_mutation_leaves_the_revision_untouched() -> None:
	document = _four_section_document()
	one = document.get_mdai_heading("One")
	revision = document._revision
	before = document.render()
	for attempt in [
		lambda: one.set_mdai_heading_body("## Escapes"),
		lambda: document.insert_mdai_heading("Late", mdai_heading_body="l", before="Absent"),
		lambda: document.replace_mdai_heading("Absent", mdai_heading_body="x"),
	]:
		with pytest.raises((ValueError, _NotFound)):
			attempt()
	assert document._revision == revision
	assert document.render() == before


def test_before_positions_new_and_existing_targets() -> None:
	document = _Document.from_text("# Alpha\n\n---\n\n## Questions\n\nq\n")
	document.upsert_mdai_heading("Tagline", mdai_heading_body=["t"], before="Questions")
	assert [mdai_body_section.mdai_heading for mdai_body_section in document.mdai_body_sections] == [
		"Tagline",
		"Questions",
	]
	document.upsert_mdai_heading("Questions", mdai_heading_body="q2", before="Tagline")
	assert [mdai_body_section.mdai_heading for mdai_body_section in document.mdai_body_sections] == [
		"Questions",
		"Tagline",
	]
	document.insert_mdai_heading("First", mdai_heading_body="f", before="Questions")
	assert [mdai_body_section.mdai_heading for mdai_body_section in document.mdai_body_sections] == [
		"First",
		"Questions",
		"Tagline",
	]
	with pytest.raises(_NotFound):
		document.insert_mdai_heading("Nowhere", mdai_heading_body="n", before="Absent")


def test_upsert_keeps_existing_casing_and_position() -> None:
	document = _Document.from_text(
		"# Alpha\n\n---\n\n## Tagline\n\nt\n\n---\n\n## Questions\n\nq\n"
	)
	handle = document.upsert_mdai_heading("TAGLINE", mdai_heading_body="replaced")
	assert handle.mdai_heading == "Tagline"
	assert handle.mdai_heading_body_text == "replaced"
	assert [mdai_body_section.mdai_heading for mdai_body_section in document.mdai_body_sections] == [
		"Tagline",
		"Questions",
	]


def test_replace_mdai_heading_keeps_the_handle_and_detaches_descendants() -> None:
	document = _Document.from_text(
		"# Alpha\n\n---\n\n## One\n\nx\n\n### Kid\n\nk\n"
	)
	one = document.get_mdai_heading("One")
	kid = one.get_mdai_heading("Kid")
	assert document.replace_mdai_heading("One", mdai_heading_body="replaced") is one
	assert one.mdai_heading_body_text == "replaced"
	assert one.mdai_headings == ()
	assert kid.line is None
	with pytest.raises(_Detached):
		kid.set_mdai_heading_body("still here?")


def test_body_text_is_mdai_heading_body_and_a_fenced_mdai_heading_stays_text() -> None:
	document = _four_section_document()
	one = document.get_mdai_heading("One")
	one.set_mdai_heading_body(
		"intro\n\n```\n## Fenced\n---\n```\n\n### Real Child\n\nchild"
	)
	assert [child.mdai_heading for child in one.mdai_headings] == ["Real Child"]
	assert "## Fenced" in one.mdai_heading_body_text_lines
	rendered = document.render()
	assert _Document.from_text(rendered).render() == rendered


def test_body_accepts_a_line_list() -> None:
	document = _four_section_document()
	handle = document.append_mdai_heading("Links", mdai_heading_body=["first", "second"])
	assert handle.mdai_heading_body_text_lines == ("first", "second")
	assert handle.mdai_heading_body_text == "first\nsecond"


def test_uniform_return_values() -> None:
	document = _four_section_document()
	appended = document.append_mdai_heading("Appended", mdai_heading_body="a")
	assert isinstance(appended, _MdaiHeadingNode)
	assert isinstance(document.insert_mdai_heading("Ins", mdai_heading_body="i", before="One"), _MdaiHeadingNode)
	assert isinstance(document.replace_mdai_heading("One", mdai_heading_body="r"), _MdaiHeadingNode)
	assert isinstance(document.upsert_mdai_heading("Ups", mdai_heading_body="u"), _MdaiHeadingNode)
	assert appended.set_mdai_heading_body("again") is appended
	assert document.set_mdai_body("## Only\n\nbody") is document
	assert document.remove_mdai_heading("Only") is None
	document.append_mdai_heading("Doomed", mdai_heading_body="d")
	assert document.get_mdai_heading("Doomed").remove() is None


def test_removing_an_absent_target_raises() -> None:
	document = _four_section_document()
	with pytest.raises(_NotFound):
		document.remove_mdai_heading("Absent")
	with pytest.raises(_NotFound):
		document.get_mdai_heading("One").remove_mdai_heading("Absent")


# --- Identity ----------------------------------------------------------------


def test_missing_h1_reports_none_and_assignment_repairs_it() -> None:
	document = _Document.from_text(_MALFORMED["no h1"])
	assert document.mdai_file_title is None
	document.mdai_file_title = "Repaired"
	assert document.render().startswith("# Repaired\n")
	with pytest.raises(ValueError):
		document.mdai_file_title = "   "


def test_definition_absence_is_distinguishable_and_clearing_works() -> None:
	document = _Document.from_text(_CONFORMING["definition only"])
	assert document.definition == "One line of definition."
	document.definition = None
	assert document.definition is None
	assert document.render() == "# Title\n\n---\n"


def test_the_definition_setter_refuses_shapes_that_would_not_reparse() -> None:
	document = _Document.create(mdai_file_title="Alpha")
	for candidate in ["", "   ", "two\nlines", "## Heading", "---", "```"]:
		with pytest.raises(ValueError):
			document.definition = candidate


def test_no_lint_adds_and_removes_the_directive() -> None:
	document = _Document.from_text(_CONFORMING["one mdai body section"])
	assert document.no_lint is False
	document.no_lint = True
	rendered = document.render()
	assert "<!-- mdai-no-lint -->" in rendered
	assert _Document.from_text(rendered).no_lint is True
	document.no_lint = False
	assert "mdai-no-lint" not in document.render()


def test_the_no_lint_directive_is_not_untitled_body_text() -> None:
	document = _Document.from_text(_CONFORMING["no lint then mdai body section"])
	assert document.no_lint is True
	assert [type(block) for block in document.blocks] == [_MdaiHeadingNode]


_CONCEPT_REFERENCE_DIRECTIVE_FILE = (
	"# Title\n\n---\n\n<!-- mdai-no-lint concept-reference -->\n\n---\n\n## Body\n\nprose\n"
)


def test_the_concept_reference_directive_round_trips() -> None:
	document = _Document.from_text(_CONCEPT_REFERENCE_DIRECTIVE_FILE)
	assert document.no_lint is False
	assert document.no_lint_concept_reference is True
	assert [type(block) for block in document.blocks] == [_MdaiHeadingNode]
	assert document.render() == _CONCEPT_REFERENCE_DIRECTIVE_FILE


def test_adding_one_directive_replaces_the_other() -> None:
	document = _Document.create(mdai_file_title="Title", no_lint=True)
	document.no_lint_concept_reference = True
	assert document.no_lint is False
	assert document.render() == (
		"# Title\n\n---\n\n<!-- mdai-no-lint concept-reference -->\n"
	)
	# Removing a form the file does not carry leaves the one it does.
	document.no_lint = False
	assert document.no_lint_concept_reference is True
	document.no_lint_concept_reference = False
	assert "mdai-no-lint" not in document.render()


def test_the_whole_file_directive_holds_over_the_concept_reference_one() -> None:
	document = _Document.from_text(
		"# Title\n\n---\n\n<!-- mdai-no-lint concept-reference -->\n"
		"<!-- mdai-no-lint -->\n"
	)
	assert document.no_lint is True
	assert document.no_lint_concept_reference is False
	assert document.blocks == ()


def test_create_keeps_its_destination(tmp_path: Path) -> None:
	target = tmp_path / "New.mdai"
	document = _Document.create(mdai_file_title="New", path=target)
	assert document.path == target
	assert _Document.create(mdai_file_title="New").path is None


def test_a_path_load_keeps_its_source_fingerprint(tmp_path: Path) -> None:
	target = tmp_path / "Alpha.mdai"
	target.write_bytes(b"# Alpha\n\n---\n")
	loaded = _Document.from_path(target)
	assert loaded.path == target
	assert loaded._source_digest is not None
	from_text = _Document.from_text("# Alpha\n\n---\n")
	assert from_text.path is None
	assert from_text._source_digest is None


# --- Blocks ------------------------------------------------------------------


def test_blocks_is_lossless_and_mdai_body_sections_is_its_cultivarion() -> None:
	document = _Document.from_text(_MALFORMED["leading prose"])
	assert [type(block) for block in document.blocks] == [_TextBlock, _MdaiHeadingNode]
	assert [mdai_body_section.mdai_heading for mdai_body_section in document.mdai_body_sections] == ["Body"]
	assert document.blocks[0].text == "untitled prose"


def test_text_block_repair_doors() -> None:
	document = _Document.from_text(_MALFORMED["leading prose"])
	block = document.blocks[0]
	assert block.replace("repaired prose") is block
	assert document.blocks[0].text == "repaired prose"
	with pytest.raises(ValueError):
		block.replace("## Structure")
	block.remove()
	assert [type(item) for item in document.blocks] == [_MdaiHeadingNode]
	with pytest.raises(_Detached):
		block.remove()


def test_source_spans_point_at_the_original_lines() -> None:
	document = _Document.from_text(
		"# Alpha\n\n---\n\n## One\n\nx\n\n### Kid\n\nk\n\n---\n\n## Two\n\ny\n"
	)
	one = document.get_mdai_heading("One")
	assert one.source_span == _SourceSpan(start_line=5, end_line=11)
	assert one.get_mdai_heading("Kid").source_span == _SourceSpan(
		start_line=9, end_line=11
	)
	assert document.get_mdai_heading("Two").source_span == _SourceSpan(
		start_line=15, end_line=17
	)


def test_source_span_is_immutable_across_mutations() -> None:
	document = _four_section_document()
	two = document.get_mdai_heading("Two")
	span = two.source_span
	document.get_mdai_heading("One").set_mdai_heading_body("a\nb\nc")
	document.insert_mdai_heading("Zero", mdai_heading_body="z", before="One")
	two.mdai_heading = "Renamed"
	assert two.source_span == span


def test_new_nodes_carry_no_source_span() -> None:
	document = _four_section_document()
	created = document.append_mdai_heading("Created", mdai_heading_body="c")
	assert created.source_span is None
	document.get_mdai_heading("One").set_mdai_heading_body("### Built\n\nb")
	assert document.get_mdai_heading("One", "Built").source_span is None


def test_current_line_follows_structure_while_provenance_holds() -> None:
	document = _four_section_document()
	two = document.get_mdai_heading("Two")
	assert two.line == 11
	document.get_mdai_heading("One").set_mdai_heading_body("a\nb\nc")
	assert two.line == 13
	document.remove_mdai_heading("One")
	assert two.line == 5
	two.mdai_heading = "Renamed"
	assert document.get_mdai_heading("Renamed").line == 5
	assert two.source_span == _SourceSpan(start_line=11, end_line=13)


def test_a_detached_handle_gives_no_current_line() -> None:
	document = _four_section_document()
	one = document.get_mdai_heading("One")
	assert one.line == 5
	one.remove()
	assert one.line is None


# --- Ownership --------------------------------------------------------------


def test_parent_links_reach_the_document_root() -> None:
	document = _Document.from_text(_CONFORMING["nested mdai headings"])
	mdai_body_section = document.get_mdai_heading("Body")
	deeper = mdai_body_section.get_mdai_heading("Deeper")
	assert mdai_body_section.parent is document
	assert deeper.parent is mdai_body_section


def test_a_removed_subtree_detaches_and_keeps_its_internal_chain() -> None:
	document = _Document.from_text(
		"# Alpha\n\n---\n\n## One\n\nx\n\n### Kid\n\nk\n\n#### Grandkid\n\ng\n"
	)
	one = document.get_mdai_heading("One")
	kid = one.get_mdai_heading("Kid")
	grandkid = kid.get_mdai_heading("Grandkid")
	one.remove()
	assert kid.parent is one
	assert grandkid.parent is kid
	assert kid.mdai_heading_body_text == "k"
	for detached in [one, kid, grandkid]:
		assert detached.line is None
		with pytest.raises(_Detached):
			detached.set_mdai_heading_body("nope")


def test_repeated_removal_raises() -> None:
	document = _four_section_document()
	one = document.get_mdai_heading("One")
	one.remove()
	with pytest.raises(_Detached):
		one.remove()


def test_cross_document_operations_are_refused() -> None:
	# No public door in this pass takes a node handle — every address is a
	# string — so the ownership guard is exercised where a handle crosses.
	left = _four_section_document()
	right = _Document.from_text("# Beta\n\n---\n\n## Other\n\no\n")
	with pytest.raises(_Ownership):
		left._owner_detach(right.get_mdai_heading("Other"))
	with pytest.raises(_Ownership):
		left.get_mdai_heading("One")._owner_detach(right.get_mdai_heading("Other"))


def test_body_input_copies_text_rather_than_adopting_nodes() -> None:
	source = _Document.from_text(
		"# Alpha\n\n---\n\n## One\n\noriginal\n\n### Kid\n\nkid body\n"
	)
	receiver = _Document.create(mdai_file_title="Beta")
	receiver.append_mdai_heading("Copied", mdai_heading_body=source.get_mdai_heading("One").mdai_heading_body)
	source.get_mdai_heading("One").set_mdai_heading_body("changed")
	assert receiver.get_mdai_heading("Copied").mdai_heading_body_text == "original"
	assert receiver.get_mdai_heading("Copied", "Kid").mdai_heading_body_text == "kid body"
	assert receiver.get_mdai_heading("Copied", "Kid") is not source.get_mdai_heading(
		"One", "Kid", required=False
	)


def test_collections_are_immutable_snapshots() -> None:
	document = _four_section_document()
	mdai_body_sections = document.mdai_body_sections
	blocks = document.blocks
	lines = document.get_mdai_heading("One").mdai_heading_body_text_lines
	assert isinstance(mdai_body_sections, tuple)
	assert isinstance(blocks, tuple)
	assert isinstance(lines, tuple)
	document.append_mdai_heading("Late", mdai_heading_body="l")
	document.get_mdai_heading("One").set_mdai_heading_body("changed")
	assert [mdai_body_section.mdai_heading for mdai_body_section in mdai_body_sections] == ["One", "Two"]
	assert len(blocks) == 2
	assert lines == ("x",)


# --- Revision invalidation --------------------------------------------------


def test_every_structural_mutation_advances_one_revision() -> None:
	document = _four_section_document()
	mutations = [
		lambda: document.append_mdai_heading("A", mdai_heading_body="a"),
		lambda: document.insert_mdai_heading("B", mdai_heading_body="b", before="A"),
		lambda: document.replace_mdai_heading("A", mdai_heading_body="a2"),
		lambda: document.upsert_mdai_heading("C", mdai_heading_body="c"),
		lambda: document.get_mdai_heading("C").set_mdai_heading_body("c2"),
		lambda: setattr(document.get_mdai_heading("C"), "mdai_heading", "D"),
		lambda: document.remove_mdai_heading("D"),
		lambda: setattr(document, "mdai_file_title", "Renamed"),
		lambda: setattr(document, "definition", "new"),
		lambda: setattr(document, "no_lint", True),
		lambda: document.set_mdai_body("## Rebuilt"),
	]
	for mutate in mutations:
		before = document._revision
		mutate()
		assert document._revision == before + 1


def test_mdai_heading_and_mdai_heading_body_changes_refresh_current_position_indexes() -> None:
	document = _four_section_document()
	one = document.get_mdai_heading("One")
	two = document.get_mdai_heading("Two")
	assert two.line == 11
	document.mdai_file_title = "A Much Longer Title"
	assert two.line == 11
	document.definition = "a definition line"
	assert two.line == 13
	one.mdai_heading = "Renamed One"
	assert two.line == 13
	one.set_mdai_heading_body("x\ny")
	assert two.line == 14


# --- Writes -------------------------------------------------------------


def test_write_requires_an_explicit_path_or_a_document_path() -> None:
	document = _Document.create(mdai_file_title="Homeless")
	with pytest.raises(ValueError):
		document.write()


def test_write_produces_lf_only_bytes_with_one_final_newline(tmp_path: Path) -> None:
	target = tmp_path / "Sample.mdai"
	document = _Document.create(mdai_file_title="Sample", definition="def")
	document.append_mdai_heading("Body", mdai_heading_body="b")
	document.write(path=target)
	data = target.read_bytes()
	assert b"\r" not in data
	assert data.endswith(b"\n") and not data.endswith(b"\n\n")


def test_path_and_fingerprint_move_only_after_a_successful_replacement(
	tmp_path: Path,
) -> None:
	target = tmp_path / "Sample.mdai"
	document = _Document.create(mdai_file_title="Sample")
	assert document.path is None
	document.write(path=target)
	assert document.path == target
	assert document._source_digest == hashlib.sha256(
		target.read_bytes()
	).hexdigest()


def test_write_does_not_implicitly_create_parent_directories(
	tmp_path: Path,
) -> None:
	target = tmp_path / "missing/Nested.mdai"
	document = _Document.create(mdai_file_title="Nested")
	with pytest.raises(OSError):
		document.write(path=target)
	assert not target.parent.exists()


def test_atomic_fault_injection_leaves_the_old_file_and_state_intact(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	target = tmp_path / "Existing.mdai"
	original = b"# Existing\n\n---\n"
	target.write_bytes(original)
	document = _Document.from_path(target)
	original_digest = document._source_digest

	def _boom(*_args: object, **_kwargs: object) -> None:
		raise OSError("simulated replace failure")

	monkeypatch.setattr(mdai_file_py_module.os, "replace", _boom)
	document.append_mdai_heading("New", mdai_heading_body="n")
	with pytest.raises(OSError):
		document.write()

	assert target.read_bytes() == original
	assert document.path == target
	assert document._source_digest == original_digest
	assert [p.name for p in tmp_path.iterdir()] == ["Existing.mdai"]


def test_render_failure_leaves_the_old_file_and_state_intact(
	tmp_path: Path,
) -> None:
	target = tmp_path / "Existing.mdai"
	original = b"# Existing\n\n---\n"
	target.write_bytes(original)
	document = _Document.from_path(target)
	original_digest = document._source_digest

	def _boom() -> str:
		raise RuntimeError("simulated render failure")

	document.render = _boom  # instance override shadows the bound method
	with pytest.raises(RuntimeError):
		document.write()

	assert target.read_bytes() == original
	assert document._source_digest == original_digest


def test_expected_absent_conflict_when_a_destination_appears_first(
	tmp_path: Path,
) -> None:
	target = tmp_path / "New.mdai"
	document = _Document.create(mdai_file_title="New", path=target)
	target.write_bytes(b"# Intruder\n\n---\n")
	with pytest.raises(_WriteConflict):
		document.write()
	assert target.read_bytes() == b"# Intruder\n\n---\n"
	assert document._source_digest is None


def test_force_overwrites_an_unexpectedly_present_destination(
	tmp_path: Path,
) -> None:
	target = tmp_path / "New.mdai"
	document = _Document.create(mdai_file_title="New", path=target)
	target.write_bytes(b"# Intruder\n\n---\n")
	document.write(force=True)
	assert target.read_bytes() == document.render().encode("utf-8")


def test_stale_disk_conflict_after_an_out_of_band_mutation(
	tmp_path: Path,
) -> None:
	target = tmp_path / "Alpha.mdai"
	target.write_bytes(b"# Alpha\n\n---\n")
	document = _Document.from_path(target)
	target.write_bytes(b"# Alpha\n\n---\n\n## Intruder\n\nsneaky\n")
	document.mdai_file_title = "Renamed"
	with pytest.raises(_WriteConflict):
		document.write()
	assert b"Intruder" in target.read_bytes()


def test_force_overwrites_stale_disk_bytes(tmp_path: Path) -> None:
	target = tmp_path / "Alpha.mdai"
	target.write_bytes(b"# Alpha\n\n---\n")
	document = _Document.from_path(target)
	target.write_bytes(b"# Alpha\n\n---\n\n## Intruder\n\nsneaky\n")
	document.mdai_file_title = "Renamed"
	document.write(force=True)
	assert b"Intruder" not in target.read_bytes()
	assert target.read_bytes() == document.render().encode("utf-8")


def test_a_path_loaded_document_expects_absent_writing_elsewhere(
	tmp_path: Path,
) -> None:
	source = tmp_path / "Source.mdai"
	source.write_bytes(b"# Source\n\n---\n")
	document = _Document.from_path(source)
	occupied = tmp_path / "Occupied.mdai"
	occupied.write_bytes(b"# Occupied\n\n---\n")
	with pytest.raises(_WriteConflict):
		document.write(path=occupied)
	fresh = tmp_path / "Fresh.mdai"
	document.write(path=fresh)
	assert fresh.exists()
	assert source.read_bytes() == b"# Source\n\n---\n"


# --- Commits ------------------------------------------------------------
#
# These exercise the real `commit_writeset` against a throwaway git
# repository rather than a double: every git call inside
# `grove_version_control_py_module` runs `git -C py_bootstrap.GROVE_FOLDER_ROOT`, so
# redirecting that one attribute redirects the whole commit path
# honestly, with no test commit ever landing in the history of this `@Grove`.


def _init_temp_git_repository(root: Path) -> None:
	subprocess.run(["git", "init", "-q"], cwd=root, check=True)
	subprocess.run(
		["git", "config", "user.email", "test@example.com"],
		cwd=root,
		check=True,
	)
	subprocess.run(
		["git", "config", "user.name", "Test"], cwd=root, check=True
	)
	(root / "README.md").write_bytes(b"seed\n")
	subprocess.run(["git", "add", "README.md"], cwd=root, check=True)
	subprocess.run(["git", "commit", "-q", "-m", "seed"], cwd=root, check=True)


def _git(*args: str, repository: Path) -> str:
	result = subprocess.run(
		["git", "-C", str(repository), *args],
		capture_output=True,
		text=True,
		check=True,
	)
	return result.stdout


@pytest.fixture
def temp_grove(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
	grove_folder_root = tmp_path / "grove"
	grove_folder_root.mkdir()
	_init_temp_git_repository(grove_folder_root)
	py_bootstrap = importlib.import_module("py_bootstrap")
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", grove_folder_root)
	return grove_folder_root


def test_commit_validates_message_shape_before_touching_the_destination(
	temp_grove: Path,
) -> None:
	target = temp_grove / "Blank.mdai"
	document = _Document.create(mdai_file_title="Blank")
	with pytest.raises(ValueError):
		document.write(path=target, commit="   ")
	assert not target.exists()


def test_commit_validates_repository_membership_before_touching_the_destination(
	tmp_path: Path, temp_grove: Path,
) -> None:
	outside = tmp_path / "Outside.mdai"
	document = _Document.create(mdai_file_title="Outside")
	with pytest.raises(ValueError):
		document.write(path=outside, commit="write: @Outside")
	assert not outside.exists()


def test_committed_write_commits_and_returns_the_sha(
	temp_grove: Path,
) -> None:
	target = temp_grove / "Note.mdai"
	document = _Document.create(mdai_file_title="Note")
	sha = document.write(path=target, commit="write: @Note")
	assert isinstance(sha, str) and sha
	assert sha == _git("rev-parse", "HEAD", repository=temp_grove).strip()
	assert _git("log", "-1", "--pretty=%s", repository=temp_grove).strip() == "write: @Note"


def test_a_committed_crlf_non_mdai_file_keeps_its_endings(
	temp_grove: Path,
) -> None:
	grove_version_control_py_module = importlib.import_module(
		"grove_version_control_py_module"
	)

	target = temp_grove / "sample.py"
	crlf_line = b"x = 1" + b"\r\n"
	target.write_bytes(crlf_line)
	sha = grove_version_control_py_module.commit_writeset(
		[target], message="write: @Sample"
	)
	assert isinstance(sha, str) and sha
	assert target.read_bytes() == crlf_line


def test_committed_write_is_lf_only_with_one_final_lf(
	temp_grove: Path,
) -> None:
	target = temp_grove / "Note.mdai"
	document = _Document.create(mdai_file_title="Note")
	document.write(path=target, commit="write: @Note")

	data = target.read_bytes()
	assert b"\r" not in data
	assert data.endswith(b"\n") and not data.endswith(b"\n\n")
	assert document.render().encode("utf-8") == data
	assert document.mdai_file_title == "Note"


def test_repeated_committed_writes_on_one_object(temp_grove: Path) -> None:
	target = temp_grove / "Repeat.mdai"
	document = _Document.create(mdai_file_title="Repeat")
	first_sha = document.write(path=target, commit="write: @Repeat (first)")
	document.append_mdai_heading("Body", mdai_heading_body="one")
	second_sha = document.write(commit="write: @Repeat (second)")
	assert first_sha != second_sha
	log = _git("log", "--pretty=%s", repository=temp_grove)
	assert "write: @Repeat (first)" in log
	assert "write: @Repeat (second)" in log


def test_commit_failure_leaves_a_synchronized_dirty_file_and_raises(
	temp_grove: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	target = temp_grove / "Dirty.mdai"
	document = _Document.create(mdai_file_title="Dirty")

	grove_version_control_py_module = importlib.import_module(
		"grove_version_control_py_module"
	)

	def _boom(*_args: object, **_kwargs: object) -> str:
		raise RuntimeError("simulated commit failure")

	monkeypatch.setattr(grove_version_control_py_module, "commit_writeset", _boom)
	with pytest.raises(RuntimeError):
		document.write(path=target, commit="write: @Dirty")

	assert target.exists()
	assert document.path == target
	assert "Dirty.mdai" in _git("status", "--porcelain", repository=temp_grove)
	assert "write: @Dirty" not in _git("log", "--pretty=%s", repository=temp_grove)


# --- `@Mdai Table` ------------------------------------------------------------


def _members_mdai_table_text() -> str:
	return (
		"# Alpha\n\n---\n\n## Members Table\n\n### Alice\n\n#### Role\n\n"
		"Engineer\n\n#### Active\n\n#### Department\n\nPlatform\n\n### Bob\n\n"
		"#### Role\n\nManager\n\n#### Active\n\n#### Department\n\nPlatform\n"
	)


def test_mdai_table_door_exposes_and_probes_each_mdai_table_by_its_mdai_heading() -> None:
	document = _Document.from_text(_members_mdai_table_text())
	assert [mdai_table.mdai_heading for mdai_table in document.mdai_tables] == ["Members Table"]
	mdai_table = document.mdai_table("members table")
	assert isinstance(mdai_table, _MdaiTable)
	assert mdai_table.mdai_heading == "Members Table"
	assert document.mdai_table("Absent Table", required=False) is None
	with pytest.raises(_NotFound):
		document.mdai_table("Absent Table")


def test_the_mdai_heading_of_an_mdai_table_must_end_with_its_suffix() -> None:
	document = _Document.from_text(_members_mdai_table_text())
	with pytest.raises(ValueError):
		document.upsert_mdai_table("Members")
	mdai_table = document.mdai_table("Members Table")
	with pytest.raises(ValueError):
		mdai_table.mdai_heading = "Members"
	mdai_table.mdai_heading = "Roster Table"
	assert document.mdai_table("Roster Table").mdai_heading == "Roster Table"


def test_live_write_through_with_parse_and_render_equivalence() -> None:
	document = _Document.create(mdai_file_title="Alpha")
	mdai_table = document.upsert_mdai_table("Members Table")
	row = mdai_table.upsert_row("Alice")
	row.set("Department", value="Engineering")
	# The mutation is visible immediately through the same handle, before
	# any render -- a live view, not a snapshot.
	assert row.column("Department").value == "Engineering"
	rendered = document.render()
	reparsed = _Document.from_text(rendered)
	assert (
		reparsed.mdai_table("Members Table").row("Alice").column("Department").value
		== "Engineering"
	)
	assert reparsed.render() == rendered


def test_repeated_lookups_need_not_share_identity_but_agree_on_state() -> None:
	document = _Document.from_text(_members_mdai_table_text())
	first = document.mdai_table("Members Table")
	second = document.mdai_table("Members Table")
	assert first is not second
	first.row("Alice").set("Role", value="Staff Engineer")
	assert second.row("Alice").column("Role").value == "Staff Engineer"


def test_row_identity_and_removal_semantics() -> None:
	document = _Document.from_text(_members_mdai_table_text())
	mdai_table = document.mdai_table("Members Table")
	alice = mdai_table.row("Alice")
	alice.id = "Alicia"
	assert mdai_table.row("Alicia") is not None
	assert mdai_table.row("Alice") is None
	assert mdai_table.upsert_row("Alicia") is not None  # same row, get-or-create
	with pytest.raises(_NotFound):
		mdai_table.remove_row("Nobody")
	assert mdai_table.remove_row("Bob") is None
	assert mdai_table.row_ids == ("Alicia",)


def test_column_identity_and_removal_semantics() -> None:
	document = _Document.from_text(_members_mdai_table_text())
	row = document.mdai_table("Members Table").row("Alice")
	role = row.column("Role")
	role.name = "Title"
	assert row.column("Title").value == "Engineer"
	assert row.column("Role") is None
	with pytest.raises(_NotFound):
		row.remove_column("Nobody")
	assert row.remove_column("Department") is None
	assert "Department" not in row.column_names


def test_boolean_by_presence_write_and_read() -> None:
	document = _Document.create(mdai_file_title="Alpha")
	row = document.upsert_mdai_table("Flags Table").upsert_row("Item")
	row.set("Enabled", value=None)
	column = row.column("Enabled")
	assert column.is_boolean is True
	assert column.value is None
	row.set("Enabled", value="yes")
	assert row.column("Enabled").is_boolean is False
	assert row.column("Enabled").value == "yes"


def test_whitespace_only_values_normalize_to_none() -> None:
	document = _Document.create(mdai_file_title="Alpha")
	row = document.upsert_mdai_table("Flags Table").upsert_row("Item")
	row.set("Blank", value="   \n  ")
	column = row.column("Blank")
	assert column.value is None
	assert column.is_boolean is True


def test_canonical_write_placement_follows_first_appearance() -> None:
	document = _Document.create(mdai_file_title="Alpha")
	mdai_table = document.upsert_mdai_table("Roster Table")
	lead = mdai_table.upsert_row("Lead")
	lead.set("A", value="a1")
	lead.set("B", value="b1")
	lead.set("C", value="c1")
	assert mdai_table.column_order == ("A", "B", "C")

	other = mdai_table.upsert_row("Other")
	other.set("A", value="a2")
	other.set("C", value="c2")  # C is known elsewhere (after B); lands after A
	assert other.column_names == ("A", "C")
	other.set("B", value="b2")  # B is known between A and C; inserted there
	assert other.column_names == ("A", "B", "C")


def test_globally_new_column_appends() -> None:
	document = _Document.create(mdai_file_title="Alpha")
	mdai_table = document.upsert_mdai_table("Roster Table")
	lead = mdai_table.upsert_row("Lead")
	lead.set("A", value="a1")
	lead.set("B", value="b1")
	lead.set("New", value="n1")
	assert lead.column_names == ("A", "B", "New")
	assert mdai_table.column_order == ("A", "B", "New")


def test_malformed_order_is_preserved_by_an_unrelated_set() -> None:
	# Row1: A then B. Row2: B then A -- an existing inconsistency the write
	# door must not silently repair when an unrelated row is touched.
	source = (
		"# Alpha\n\n---\n\n## Roster Table\n\n### Row1\n\n#### A\n\nx\n\n"
		"#### B\n\ny\n\n### Row2\n\n#### B\n\nz\n\n#### A\n\nw\n"
	)
	document = _Document.from_text(source)
	mdai_table = document.mdai_table("Roster Table")
	before = _scan_mdai_table_format(document)
	assert any(f.code == "table-inconsistent-order" for f in before)

	third = mdai_table.upsert_row("Row3")
	third.set("C", value="new")

	after = _scan_mdai_table_format(document)
	assert any(f.code == "table-inconsistent-order" for f in after)
	assert mdai_table.row("Row1").column_names == ("A", "B")
	assert mdai_table.row("Row2").column_names == ("B", "A")


def test_a_column_may_be_absent_from_every_row_but_some() -> None:
	# No row holds every column, as an Arguments Table where `Required` and
	# `Default` never share a row: the rows agree on the order of each pair
	# they share, so the `@Mdai Table` is well formed.
	source = (
		"# Alpha\n\n---\n\n## Gap Table\n\n### Lead\n\n#### A\n\na1\n\n"
		"#### C\n\nc1\n\n### Second\n\n#### A\n\na2\n\n#### B\n\nb2\n"
	)
	document = _Document.from_text(source)
	assert document.mdai_table("Gap Table").column_order == ("A", "C", "B")
	assert _scan_mdai_table_format(document) == []


def test_set_placement_follows_the_derived_order() -> None:
	# The lead row omits the middle column: placement for a brand new row
	# uses the derived order, mechanically consistent even though that
	# order is not what a human intended.
	source = (
		"# Alpha\n\n---\n\n## Gap Table\n\n### Lead\n\n#### A\n\na1\n\n"
		"#### C\n\nc1\n\n### Second\n\n#### A\n\na2\n\n#### B\n\nb2\n\n"
		"#### C\n\nc2\n"
	)
	document = _Document.from_text(source)
	mdai_table = document.mdai_table("Gap Table")
	derived = mdai_table.column_order
	assert derived == ("A", "C", "B")

	third = mdai_table.upsert_row("Third")
	third.set("B", value="b3")
	third.set("A", value="a3")
	third.set("C", value="c3")
	assert third.column_names == derived


def test_row_and_column_ambiguous_lookups_raise_and_stay_positional() -> None:
	source = (
		"# Alpha\n\n---\n\n## Dup Table\n\n### Same\n\n#### X\n\n1\n\n"
		"### SAME\n\n#### X\n\n2\n"
	)
	document = _Document.from_text(source)
	mdai_table = document.mdai_table("Dup Table")
	assert mdai_table.row_ids == ("Same", "SAME")
	with pytest.raises(_Ambiguous):
		mdai_table.row("same")


def test_scan_mdai_table_format_flags_every_malformed_shape() -> None:
	source = (
		"# Alpha\n\n---\n\n## Bad Table\n\n"
		"stray text\n\n"
		"#### Wrong Level\n\nv\n\n"
		"### \n\nblank row\n\n"
		"### One\n\n"
		"row text\n\n"
		"#### \n\nblank col\n\n"
		"#### X\n\nfirst\n\n"
		"#### X\n\nsecond\n\n"
		"#### Nested\n\nvalue\n\n"
		"##### Too Deep\n\ndeep\n\n"
		"### One\n\n#### X\n\ndup row\n"
	)
	document = _Document.from_text(source)
	findings = _scan_mdai_table_format(document)
	codes = {f.code for f in findings}
	assert codes == {
		"table-stray-text",
		"table-wrong-level-child",
		"table-blank-row",
		"table-blank-column",
		"table-duplicate-column",
		"table-nested-cell-content",
		"table-duplicate-row",
	}
	for finding in findings:
		assert isinstance(finding, _MdaiTableFinding)
		assert isinstance(finding.span, _SourceSpan)


def test_scan_mdai_table_format_is_silent_on_a_conforming_mdai_table() -> None:
	document = _Document.from_text(_members_mdai_table_text())
	assert _scan_mdai_table_format(document) == []


def test_mdai_table_detection_requires_the_suffix_as_the_final_word() -> None:
	# `MdaiTable` merely ends in the letters -- a camel-case identifier
	# carries no format suffix, per `@Mdai Table Standard - Format`.
	source = (
		"# Alpha\n\n---\n\n## MdaiTable\n\n"
		"Documentation prose for a class of that name, not cell data.\n\n"
		"---\n\n## Roster Table\n\n### Item\n\n#### Kind\n\nvalue\n"
	)
	document = _Document.from_text(source)
	assert [mdai_table.mdai_heading for mdai_table in document.mdai_tables] == ["Roster Table"]
	assert document.mdai_table("MdaiTable", required=False) is None
	assert _scan_mdai_table_format(document) == []


def test_a_bare_suffix_is_an_mdai_table_and_still_scanned() -> None:
	# An `@Mdai Body Section - Title` that IS the exact suffix still ends with it -- a bare
	# `## Table` is still an `@Mdai Table`, and its stray `@Mdai Heading - Body - Text` still reports.
	source = (
		"# Alpha\n\n---\n\n## Table\n\n"
		"stray text directly under the bare suffix\n\n"
		"### Item\n\n#### Kind\n\nvalue\n"
	)
	document = _Document.from_text(source)
	assert [mdai_table.mdai_heading for mdai_table in document.mdai_tables] == ["Table"]
	findings = _scan_mdai_table_format(document)
	assert [finding.code for finding in findings] == ["table-stray-text"]


def test_mdai_table_creation_and_a_changed_mdai_heading_refuse_a_camel_case_suffix() -> None:
	document = _Document.create(mdai_file_title="Alpha")
	with pytest.raises(ValueError):
		document.upsert_mdai_table("MdaiTable")
	mdai_table = document.upsert_mdai_table("Members Table")
	with pytest.raises(ValueError):
		mdai_table.mdai_heading = "MembersTable"
	mdai_table.mdai_heading = "Table"
	assert document.mdai_table("Table").mdai_heading == "Table"


def test_removing_an_mdai_table_invalidates_its_row_and_column_handles() -> None:
	document = _Document.from_text(_members_mdai_table_text())
	mdai_table = document.mdai_table("Members Table")
	row = mdai_table.row("Alice")
	column = row.column("Role")
	mdai_table.remove()
	with pytest.raises(_Detached):
		row.set("Role", value="x")
	with pytest.raises(_Detached):
		column.value
	assert document.mdai_table("Members Table", required=False) is None


def test_retitling_the_h2_of_an_mdai_table_away_from_the_suffix_invalidates_its_views() -> None:
	document = _Document.from_text(_members_mdai_table_text())
	row = document.mdai_table("Members Table").row("Alice")
	column = row.column("Role")
	# Bypasses the `@Mdai Table` door entirely -- a plain rename of the
	# `@Mdai Body Section - Title`, the scenario `@Mdai File Py Module Wrapper - MdaiTable` names.
	document.get_mdai_heading("Members Table").mdai_heading = "Members"
	with pytest.raises(_Detached):
		row.id
	with pytest.raises(_Detached):
		column.value


def test_ownership_error_is_reachable_through_mdai_table_row_handles() -> None:
	left = _Document.from_text(_members_mdai_table_text())
	right = _Document.from_text(_members_mdai_table_text())
	left_row = left.mdai_table("Members Table").row("Alice")
	right_row = right.mdai_table("Members Table").row("Bob")
	with pytest.raises(_Ownership):
		left_row._node._parent._owner_detach(right_row._node)


def test_uniform_mdai_table_return_values() -> None:
	document = _Document.create(mdai_file_title="Alpha")
	mdai_table = document.upsert_mdai_table("Roster Table")
	assert isinstance(mdai_table, _MdaiTable)
	row = mdai_table.upsert_row("Item")
	assert isinstance(row, _Row)
	assert row.set("X", value="v") is row
	column = row.column("X")
	assert isinstance(column, _Column)
	assert row.remove_column("X") is None
	assert mdai_table.remove_row("Item") is None
	assert mdai_table.remove() is None


def _nested_mdai_table_text() -> str:
	# One `### Arguments Table` under each `## <function>`, as a module
	# Wrapper holds them, and one at H4 under a `### <method>`.
	return (
		"# Alpha\n\n---\n\n"
		"## from_text\n\nLoads a document.\n\n"
		"### Arguments Table\n\n#### text\n\n##### Positional\n\n##### Type\n\nstr\n\n"
		"---\n\n"
		"## MdaiFile\n\n"
		"### write\n\nSaves a document.\n\n"
		"#### Arguments Table\n\n##### path\n\n###### Type\n\nPath | None\n\n"
		"##### commit\n\n###### Type\n\nstr | None\n"
	)


def test_an_mdai_table_at_h3_is_reached_by_its_path() -> None:
	document = _Document.from_text(_nested_mdai_table_text())
	mdai_table = document.mdai_table("from_text", "arguments table")
	assert mdai_table.mdai_heading == "Arguments Table"
	assert mdai_table.row_ids == ("text",)
	row = mdai_table.row("text")
	assert row.column_names == ("Positional", "Type")
	assert row.column("Positional").is_boolean
	assert row.column("Type").value == "str"
	# The same `@Mdai Table`, from the node above it.
	from_node = document.get_mdai_heading("from_text").mdai_table("Arguments Table")
	assert from_node.row_ids == ("text",)
	# A path that stops short of the `@Mdai Table` names no `@Mdai Table`.
	assert document.mdai_table("from_text", required=False) is None
	with pytest.raises(_NotFound):
		document.mdai_table("from_text")
	assert _scan_mdai_table_format(document) == []


def test_an_mdai_table_at_h4_keeps_its_columns_at_h6() -> None:
	document = _Document.from_text(_nested_mdai_table_text())
	mdai_table = document.mdai_table("MdaiFile", "write", "Arguments Table")
	assert mdai_table.row_ids == ("path", "commit")
	assert mdai_table.column_order == ("Type",)
	mdai_table.row("commit").set("Default", value="None")
	mdai_table.upsert_row("force").set("Type", value="bool")
	reparsed = _Document.from_text(document.render())
	again = reparsed.mdai_table("MdaiFile", "write", "Arguments Table")
	assert again.row("commit").column("Default").value == "None"
	assert again.row("force").column("Type").value == "bool"
	assert again.row("force")._node.level == 5
	assert again.row("force").column("Type")._node.level == 6
	assert _scan_mdai_table_format(reparsed) == []


def test_mdai_tables_holds_each_mdai_table_at_every_level_in_document_order() -> None:
	document = _Document.from_text(
		_nested_mdai_table_text() + "\n---\n\n## Roster Table\n\n### Item\n\n#### Kind\n\nvalue\n"
	)
	assert [mdai_table.mdai_heading for mdai_table in document.mdai_tables] == [
		"Arguments Table",
		"Arguments Table",
		"Roster Table",
	]
	writer = document.get_mdai_heading("MdaiFile")
	assert [mdai_table.row_ids for mdai_table in writer.mdai_tables] == [("path", "commit")]


def test_a_nested_mdai_table_is_held_to_every_rule_of_the_format() -> None:
	source = (
		"# Alpha\n\n---\n\n## Function\n\n"
		"### Arguments Table\n\nstray text\n\n"
		"#### text\n\n##### Type\n\nstr\n\n##### Type\n\nbytes\n\n"
		"#### TEXT\n\n##### Type\n\nstr\n"
	)
	document = _Document.from_text(source)
	codes = [f.code for f in document.lint(context=_ResolutionContext(stems=frozenset()))]
	assert codes.count("table-stray-text") == 1
	assert codes.count("table-duplicate-column") == 1
	assert codes.count("table-duplicate-row") == 1


def test_an_mdai_table_at_h5_or_h6_is_refused() -> None:
	source = (
		"# Alpha\n\n---\n\n## One\n\n### Two\n\n#### Three\n\n"
		"##### Arguments Table\n\n###### text\n\n"
		"---\n\n## Four\n\n### Five\n\n#### Six\n\n##### Seven\n\n###### Last Table\n"
	)
	document = _Document.from_text(source)
	findings = _scan_mdai_table_format(document)
	assert [(f.code, f.span.start_line) for f in findings] == [
		("table-too-deep", 11),
		("table-too-deep", 25),
	]
	assert findings[0].severity == "error"
	assert document.mdai_tables == ()
	assert document.mdai_table("One", "Two", "Three", "Arguments Table", required=False) is None
	with pytest.raises(_NotFound):
		document.mdai_table("One", "Two", "Three", "Arguments Table")
	with pytest.raises(ValueError, match="H4 at most"):
		document.get_mdai_heading("One", "Two", "Three").upsert_mdai_table("Other Table")


def test_an_mdai_heading_inside_an_mdai_table_is_part_of_it_whatever_its_title() -> None:
	source = (
		"# Alpha\n\n---\n\n## Members Table\n\n"
		"### Lookup Table\n\n#### Role\n\nEngineer\n"
	)
	document = _Document.from_text(source)
	assert [mdai_table.mdai_heading for mdai_table in document.mdai_tables] == ["Members Table"]
	assert document.mdai_table("Members Table", "Lookup Table", required=False) is None
	assert document.mdai_table("Members Table").row("Lookup Table").column("Role").value == "Engineer"
	assert _scan_mdai_table_format(document) == []
	with pytest.raises(ValueError, match="part of an `@Mdai Table`"):
		document.get_mdai_heading("Members Table", "Lookup Table").upsert_mdai_table("Inner Table")


def test_a_nested_mdai_table_is_built_and_removed_under_its_mdai_heading() -> None:
	document = _Document.create(mdai_file_title="Alpha")
	function = document.append_mdai_heading("from_text", mdai_heading_body="Loads a document.")
	mdai_table = function.upsert_mdai_table("Arguments Table")
	mdai_table.upsert_row("text").set("Type", value="str")
	assert function.upsert_mdai_table("arguments table").row_ids == ("text",)
	with pytest.raises(ValueError):
		function.upsert_mdai_table("Arguments")
	assert "### Arguments Table\n\n#### text\n\n##### Type\n\nstr\n" in document.render()
	function.remove_mdai_table("Arguments Table")
	assert function.mdai_table("Arguments Table", required=False) is None
	with pytest.raises(_NotFound):
		function.remove_mdai_table("Arguments Table")


def test_retitling_a_nested_mdai_table_away_from_the_suffix_invalidates_its_views() -> None:
	document = _Document.from_text(_nested_mdai_table_text())
	mdai_table = document.mdai_table("MdaiFile", "write", "Arguments Table")
	row = mdai_table.row("path")
	column = row.column("Type")
	document.get_mdai_heading("MdaiFile", "write", "Arguments Table").mdai_heading = "Arguments"
	with pytest.raises(_Detached):
		mdai_table.row_ids
	with pytest.raises(_Detached):
		row.id
	with pytest.raises(_Detached):
		column.value


def test_a_cell_of_a_nested_mdai_table_is_named_by_its_full_heading_path(
	tmp_path: Path,
) -> None:
	context = _mdai_heading_context(
		tmp_path,
		stem="Known",
		mdai_body=_nested_mdai_table_text().split("---\n\n", 1)[1],
	)
	document = _Document.from_text(
		"# Alpha\n\n---\n\n## X\n\n"
		"`@Known - from_text - Arguments Table - text - Type` and "
		"`@Known - MdaiFile - write - Arguments Table - commit - Type`\n"
	)
	assert document.lint(context=context) == ()
	broken = _Document.from_text(
		"# Alpha\n\n---\n\n## X\n\n`@Known - from_text - Arguments Table - text - Default`\n"
	)
	assert [f.code for f in broken.lint(context=context)] == ["concept-reference-heading-missing"]


# --- Lint --------------------------------------------------------------------


def test_no_lint_returns_no_findings() -> None:
	document = _Document.create(mdai_file_title="Alpha", no_lint=True)
	assert document.lint(context=_ResolutionContext(stems=frozenset())) == ()


def test_the_concept_reference_directive_silences_concept_references_and_keeps_shape() -> None:
	context = _ResolutionContext(stems=frozenset())
	quiet = _Document.from_text(
		"# T\n\n---\n\n<!-- mdai-no-lint concept-reference -->\n\n---\n\n"
		"## Body\n\n`@Missing`\n"
	)
	assert quiet.lint(context=context) == ()
	# The same `@Concept Reference` under a second H2 that lacks its separator.
	broken = _Document.from_text(
		"# T\n\n---\n\n<!-- mdai-no-lint concept-reference -->\n\n---\n\n"
		"## One\n\nbody\n\n## Two\n\n`@Missing`\n"
	)
	codes = [f.code for f in broken.lint(context=context)]
	assert "heading-missing-separator" in codes
	assert all(not code.startswith("concept-reference-") for code in codes)


def test_a_directive_naming_a_shape_family_is_body_text() -> None:
	# Shape findings have no directive form, so this line silences nothing
	# and is itself text under no H2.
	document = _Document.from_text(
		"# T\n\n---\n\n<!-- mdai-no-lint heading -->\n\n---\n\n## Body\n\nprose\n"
	)
	assert document.no_lint is False
	assert document.no_lint_concept_reference is False
	codes = [
		f.code
		for f in document.lint(context=_ResolutionContext(stems=frozenset()))
	]
	assert "body-untitled-text" in codes


def test_one_injected_context_serves_a_ecosystem_pass() -> None:
	context = _ResolutionContext(stems=frozenset({"Known"}))
	first = _Document.from_text("# One\n\n---\n\n## Body\n\n`@Known`\n")
	second = _Document.from_text("# Two\n\n---\n\n## Body\n\n`@Missing`\n")
	assert first.lint(context=context) == ()
	broken = second.lint(context=context)
	assert [f.code for f in broken] == ["concept-reference-broken"]


def test_a_placeholder_around_a_real_stem_is_flagged() -> None:
	context = _ResolutionContext(stems=frozenset({"Known"}))
	document = _Document.from_text(
		"# One\n\n---\n\n## Body\n\n`@<Known> Table` fills `@<Concept Name> - <Heading>`\n"
	)
	assert [f.code for f in document.lint(context=context)] == ["concept-reference-placeholder-stem"]


def test_a_wrapped_concept_reference_is_spans_lines_and_not_a_missing_mdai_heading() -> None:
	path = _Document.from_stem("Grove Version Control").path
	context = _ResolutionContext(
		stems=frozenset({"Grove Version Control"}),
		stem_paths={"Grove Version Control": (path,)},
	)
	document = _Document.from_text(
		"# T\n\n---\n\n## Body\n\n"
		"`@Grove Version Control - Targeted Writeset\n"
		"Contract`\n"
	)
	findings = document.lint(context=context)
	assert [finding.code for finding in findings] == ["concept-reference-spans-lines"]
	assert findings[0].span.end_line > findings[0].span.start_line


def test_missing_h1_reports_a_lint_finding() -> None:
	document = _Document.from_text(_MALFORMED["no h1"])
	findings = document.lint(context=_ResolutionContext(stems=frozenset()))
	assert findings[0].code == "file-title-missing"
	assert findings[0].severity == "error"


def test_file_title_stem_mismatch_is_reported_only_for_a_path_loaded_document(
	tmp_path: Path,
) -> None:
	from_text = _Document.from_text("# Wrong Name\n\n---\n")
	assert from_text.lint(context=_ResolutionContext(stems=frozenset())) == ()

	target = tmp_path / "Correct Name.mdai"
	target.write_bytes(b"# Wrong Name\n\n---\n")
	loaded = _Document.from_path(target)
	findings = loaded.lint(context=_ResolutionContext(stems=frozenset()))
	assert [f.code for f in findings] == ["file-title-stem-mismatch"]
	assert isinstance(findings[0].span, _SourceSpan)


def test_preamble_extra_content_reports_a_finding_with_a_span() -> None:
	document = _Document.from_text(_MALFORMED["multiline definition"])
	findings = document.lint(context=_ResolutionContext(stems=frozenset()))
	extra = [f for f in findings if f.code == "preamble-extra-content"]
	assert len(extra) == 1
	assert extra[0].severity == "error"
	assert extra[0].span.start_line == 3
	assert extra[0].span.end_line == 4


def test_a_duplicate_and_an_empty_mdai_heading_report_findings_at_every_level() -> None:
	document = _Document.from_text(
		"# Alpha\n\n---\n\n## One\n\nx\n\n### Kid\n\nk\n\n### KID\n\nk2\n\n"
		"---\n\n## \n\nempty\n"
	)
	findings = document.lint(context=_ResolutionContext(stems=frozenset()))
	codes = {f.code for f in findings}
	assert "heading-duplicate" in codes
	assert "heading-empty" in codes


def test_mdai_table_findings_are_folded_into_lint() -> None:
	source = (
		"# Alpha\n\n---\n\n## Bad Table\n\n### One\n\n#### X\n\n1\n\n"
		"#### X\n\n2\n"
	)
	document = _Document.from_text(source)
	findings = document.lint(context=_ResolutionContext(stems=frozenset()))
	assert any(f.code == "table-duplicate-column" for f in findings)


def test_concept_reference_findings_carry_stable_codes_and_spans() -> None:
	context = _ResolutionContext(stems=frozenset({"Known Thing"}))
	document = _Document.from_text(
		"# Alpha\n\n---\n\n## Body\n\n`@Known Thing` and `@Unknown Thing` "
		"and @Known Thing bare.\n"
	)
	findings = document.lint(context=context)
	by_code = {f.code: f for f in findings}
	assert by_code["concept-reference-broken"].severity == "error"
	assert by_code["concept-reference-broken"].message.startswith("`@Unknown Thing`")
	assert isinstance(by_code["concept-reference-broken"].span, _SourceSpan)
	assert by_code["concept-reference-bare-mention"].severity == "error"
	assert isinstance(by_code["concept-reference-bare-mention"].span, _SourceSpan)


def test_valid_concept_references_produce_no_finding() -> None:
	context = _ResolutionContext(stems=frozenset({"Known Thing"}))
	document = _Document.from_text(
		"# Alpha\n\n---\n\n## Body\n\n`@Known Thing`\n"
	)
	assert document.lint(context=context) == ()


def _mdai_heading_context(tmp_path: Path, *, stem: str, mdai_body: str) -> _ResolutionContext:
	target = tmp_path / f"{stem}.mdai"
	target.write_text(f"# {stem}\n\n---\n\n{mdai_body}", encoding="utf-8")
	return _ResolutionContext(
		stems=frozenset({stem}),
		stem_paths={stem: (target,)},
	)


def test_mdai_heading_path_resolves_edge_addressed_segments(
	tmp_path: Path,
) -> None:
	context = _mdai_heading_context(
		tmp_path, stem="Known", mdai_body="## Body\n\n#### Fourth\n\nvalue\n"
	)
	document = _Document.from_text(
		"# Alpha\n\n---\n\n## X\n\n`@Known - Body - Fourth`\n"
	)
	assert document.lint(context=context) == ()


def test_mdai_heading_path_missing_reports_an_error(tmp_path: Path) -> None:
	context = _mdai_heading_context(
		tmp_path, stem="Known", mdai_body="## Body\n\nhi\n"
	)
	document = _Document.from_text(
		"# Alpha\n\n---\n\n## X\n\n`@Known - Absent`\n"
	)
	findings = document.lint(context=context)
	assert [f.code for f in findings] == ["concept-reference-heading-missing"]
	assert findings[0].severity == "error"
	assert findings[0].message.startswith("`@Known - Absent`")
	assert isinstance(findings[0].span, _SourceSpan)


def test_mdai_heading_path_ambiguous_is_a_finding_not_a_raise(
	tmp_path: Path,
) -> None:
	context = _mdai_heading_context(
		tmp_path, stem="Known", mdai_body="## Same\n\na\n\n---\n\n## SAME\n\nb\n"
	)
	document = _Document.from_text(
		"# Alpha\n\n---\n\n## X\n\n`@Known - same`\n"
	)
	findings = document.lint(context=context)
	assert [f.code for f in findings] == ["concept-reference-heading-ambiguous"]
	assert findings[0].severity == "error"


def test_mdai_heading_path_reaches_a_concept_reference_in_an_mdai_heading_by_its_name(
	tmp_path: Path,
) -> None:
	context = _mdai_heading_context(
		tmp_path,
		stem="Known",
		mdai_body="## Body\n\n### `@Coloring Book`\n\nvalue\n",
	)
	document = _Document.from_text(
		"# Alpha\n\n---\n\n## X\n\n`@Known - Body - Coloring Book`\n"
	)
	assert document.lint(context=context) == ()


def test_mdai_heading_path_to_a_concept_reference_in_an_mdai_heading_beside_its_bare_name_is_ambiguous(
	tmp_path: Path,
) -> None:
	context = _mdai_heading_context(
		tmp_path,
		stem="Known",
		mdai_body="## `@Book`\n\na\n\n---\n\n## Book\n\nb\n",
	)
	document = _Document.from_text(
		"# Alpha\n\n---\n\n## X\n\n`@Known - Book`\n"
	)
	findings = document.lint(context=context)
	assert [f.code for f in findings] == ["concept-reference-heading-ambiguous"]


def test_own_mdai_heading_mention_reaches_a_concept_reference_in_an_mdai_heading_by_its_name() -> None:
	context = _ResolutionContext(stems=frozenset({"Coloring Book"}))
	document = _Document.from_text(
		"# Alpha\n\n---\n\n## X\n\nSee `### Coloring Book`.\n\n"
		"### `@Coloring Book`\n\nvalue\n"
	)
	assert document.lint(context=context) == ()


_FENCED_TARGET_BODY = (
	"## Format\n\n"
	"```mdai\n"
	"# [ title ]\n\n---\n\n## Slot\n\nfill\n\n### Deeper\n\nmore\n"
	"```\n\n"
	"---\n\n"
	"## Plain\n\n"
	"```\n## Hidden\n```\n"
)


def test_mdai_heading_path_steps_into_an_mdai_fence(tmp_path: Path) -> None:
	context = _mdai_heading_context(tmp_path, stem="Known", mdai_body=_FENCED_TARGET_BODY)
	document = _Document.from_text(
		"# Alpha\n\n---\n\n## X\n\n"
		"`@Known - Format - Slot`\n\n`@Known - Format - Slot - Deeper`\n"
	)
	assert document.lint(context=context) == ()


def test_a_fenced_mdai_heading_is_reached_only_through_its_holder(
	tmp_path: Path,
) -> None:
	context = _mdai_heading_context(tmp_path, stem="Known", mdai_body=_FENCED_TARGET_BODY)
	document = _Document.from_text(
		"# Alpha\n\n---\n\n## X\n\n`@Known - Slot`\n"
	)
	findings = document.lint(context=context)
	assert [f.code for f in findings] == ["concept-reference-heading-missing"]


def test_an_untagged_fence_stays_text_to_an_mdai_heading_path(tmp_path: Path) -> None:
	context = _mdai_heading_context(tmp_path, stem="Known", mdai_body=_FENCED_TARGET_BODY)
	document = _Document.from_text(
		"# Alpha\n\n---\n\n## X\n\n`@Known - Plain - Hidden`\n"
	)
	findings = document.lint(context=context)
	assert [f.code for f in findings] == ["concept-reference-heading-missing"]


def test_a_fenced_mdai_heading_matching_a_real_child_is_ambiguous(
	tmp_path: Path,
) -> None:
	context = _mdai_heading_context(
		tmp_path,
		stem="Known",
		mdai_body="## Format\n\n```mdai\n## Slot\n```\n\n### Slot\n\nreal\n",
	)
	document = _Document.from_text(
		"# Alpha\n\n---\n\n## X\n\n`@Known - Format - Slot`\n"
	)
	findings = document.lint(context=context)
	assert [f.code for f in findings] == ["concept-reference-heading-ambiguous"]


def test_get_mdai_heading_keeps_an_mdai_fence_as_text() -> None:
	document = _Document.from_text(f"# Known\n\n---\n\n{_FENCED_TARGET_BODY}")
	assert document.get_mdai_heading("Format", "Slot", required=False) is None
	assert document.get_mdai_heading("Format").mdai_headings == ()


def test_read_concept_reference_reads_a_fenced_mdai_heading(
	monkeypatch: pytest.MonkeyPatch,
) -> None:
	fixture = _Document.from_text(f"# Known\n\n---\n\n{_FENCED_TARGET_BODY}")
	monkeypatch.setattr(
		_Document, "from_stem", classmethod(lambda cls, stem: fixture)
	)
	assert _Document.read_concept_reference("Known - Format - Slot") == "fill"
	assert _Document.read_concept_reference(
		"Known - Plain - Hidden", required=False
	) is None
	with pytest.raises(_NotFound):
		_Document.read_concept_reference("Known - Plain - Hidden")


def _fence_lint(fence: str, *, tag: str = "mdai") -> list[tuple[str, int]]:
	# The fence opens on line 7, so its first content line is line 8.
	document = _Document.from_text(
		f"# Alpha\n\n---\n\n## Format\n\n```{tag}\n{fence}```\n"
	)
	context = _ResolutionContext(stems=frozenset())
	return [
		(finding.code, finding.span.start_line)
		for finding in document.lint(context=context)
	]


def test_a_whole_file_mdai_fence_is_judged_on_its_own_lines() -> None:
	fence = "# Title\n\n---\n\n## One\n\ntext\n\n## Two\n\ntext\n"
	assert _fence_lint(fence) == [
		("heading-missing-separator", 16),
		("non-canonical-form", 16),
	]


def test_an_untagged_fence_is_not_judged() -> None:
	fence = "# Title\n\n---\n\n## One\n\ntext\n\n## Two\n\ntext\n"
	assert _fence_lint(fence, tag="") == []


def test_a_slot_stands_where_an_h2_would_in_an_mdai_fence() -> None:
	fence = (
		"# [ title ]\n\n---\n\n[ a partial ]\n\n---\n\n"
		"## Body\n\ntext\n\n---\n\n[ ... | Repeat. ]\n"
	)
	assert _fence_lint(fence) == []


def test_text_where_an_h2_would_stand_is_still_a_finding() -> None:
	fence = "# Title\n\n---\n\nloose text\n\n---\n\n## Body\n\ntext\n"
	assert _fence_lint(fence) == [("body-untitled-text", 12)]


def test_a_slot_carries_no_mdai_heading_to_judge() -> None:
	fence = (
		"# Title\n\n---\n\n## Body\n\n"
		"### [ argument - name ]\n\ntext\n\n### Real - Title\n\ntext\n"
	)
	assert _fence_lint(fence) == [("heading-address-delimiter", 18)]


def test_an_mdai_fence_holds_a_shorter_fence_whole() -> None:
	document = _Document.from_text(
		"# Alpha\n\n---\n\n## Format\n\n"
		"````mdai\n# Title\n\n---\n\n## Use\n\n```\n## Not A Heading\n```\n\n"
		"---\n\n## Later\n\ntext\n````\n"
	)
	context = _ResolutionContext(
		stems=frozenset({"Alpha"}),
		stem_paths={},
	)
	assert document.lint(context=context) == ()
	assert [
		node.mdai_heading
		for node in mdai_file_py_module._concept_reference_children(
			document.get_mdai_heading("Format")
		)
	] == ["Use", "Later"]


def test_a_fragment_fence_opens_at_any_level_without_a_separator() -> None:
	assert _fence_lint("### Row\n\ntext\n\n\n#### Cell\n") == []
	assert _fence_lint("## One\n\ntext\n\n---\n\n## Two\n") == []
	assert _fence_lint("## One\n\ntext\n\n## Two\n") == [
		("heading-missing-separator", 12),
	]


def test_a_fragment_fence_has_no_preamble_boundary_to_spare_a_stray_separator() -> None:
	assert _fence_lint("text\n\n---\n\nmore text\n") == [("separator-stray", 10)]
	assert _fence_lint("text\n\n---\n\nmore\n\n---\n\nmore\n") == [
		("separator-stray", 10),
		("separator-stray", 14),
	]
	assert _fence_lint("text\n\n---\n\n## One\n\nbody\n") == []


def _own_mdai_heading_lint(mdai_body: str) -> list[tuple[str, str, int]]:
	document = _Document.from_text(f"# Alpha\n\n---\n\n{mdai_body}")
	context = _ResolutionContext(stems=frozenset())
	return [
		(finding.code, finding.severity, finding.span.start_line)
		for finding in document.lint(context=context)
	]


def test_a_backticked_mdai_heading_names_one_in_its_own_file() -> None:
	mdai_body = (
		"## Body\n\nSee `## Later` and `### deeper`.\n\n"
		"### Deeper\n\ntext\n\n---\n\n## Later\n\ntext\n"
	)
	assert _own_mdai_heading_lint(mdai_body) == []


def test_a_backticked_mdai_heading_that_names_none_is_an_error() -> None:
	mdai_body = "## Body\n\nSee `## Absent`.\n"
	assert _own_mdai_heading_lint(mdai_body) == [
		("concept-reference-own-heading-missing", "error", 7),
	]


def test_a_backticked_mdai_heading_must_carry_the_level() -> None:
	mdai_body = "## Body\n\nSee `## Deeper`.\n\n### Deeper\n\ntext\n"
	assert _own_mdai_heading_lint(mdai_body) == [
		("concept-reference-own-heading-missing", "error", 7),
	]


def test_an_mdai_heading_inside_an_mdai_fence_counts_as_the_files_own() -> None:
	mdai_body = (
		"## Instructions\n\n`## Slot` holds the value.\n\n---\n\n"
		"## Format\n\n```mdai\n# [ title ]\n\n---\n\n## Slot\n\n[ value ]\n```\n"
	)
	assert _own_mdai_heading_lint(mdai_body) == []


def test_what_is_not_the_form_is_not_judged() -> None:
	mdai_body = (
		"## Body\n\n"
		"A placeholder `### <path>`, a directive `# noqa: F401`, and a quoted "
		"`` `## Absent` `` are not the form.\n\n"
		"```\n`## Fenced`\n```\n"
	)
	assert _own_mdai_heading_lint(mdai_body) == []


def test_the_concept_reference_directive_silences_a_backticked_mdai_heading() -> None:
	document = _Document.from_text(
		"# Alpha\n\n---\n\n<!-- mdai-no-lint concept-reference -->\n\n---\n\n"
		"## Body\n\nSee `## Absent`.\n"
	)
	context = _ResolutionContext(stems=frozenset())
	assert document.lint(context=context) == ()


def test_mdai_heading_path_with_an_empty_segment_is_a_finding_not_a_raise(
	tmp_path: Path,
) -> None:
	context = _mdai_heading_context(
		tmp_path, stem="Known", mdai_body="## Body\n\nhi\n"
	)
	document = _Document.from_text(
		"# Alpha\n\n---\n\n## X\n\n`@Known - `\n"
	)
	findings = document.lint(context=context)
	assert [f.code for f in findings] == ["concept-reference-heading-malformed"]
	assert findings[0].severity == "error"


def test_mdai_heading_path_on_non_mdai_stem_is_an_error(tmp_path: Path) -> None:
	target = tmp_path / "Known Thing.py"
	target.write_text("x = 1\n", encoding="utf-8")
	context = _ResolutionContext(
		stems=frozenset({"Known Thing"}),
		stem_paths={"Known Thing": (target,)},
	)
	document = _Document.from_text(
		"# Alpha\n\n---\n\n## X\n\n`@Known Thing - Heading`\n"
	)
	findings = document.lint(context=context)
	assert [f.code for f in findings] == ["concept-reference-heading-non-mdai"]
	assert findings[0].severity == "error"


def test_mdai_heading_path_prefers_the_mdai_when_a_stem_has_other_files(
	tmp_path: Path,
) -> None:
	mdai = tmp_path / "Known.mdai"
	other = tmp_path / "Known.py"
	mdai.write_text("# Known\n\n---\n\n## Body\n\nhi\n", encoding="utf-8")
	other.write_text("x = 1\n", encoding="utf-8")
	context = _ResolutionContext(
		stems=frozenset({"Known"}),
		stem_paths={"Known": (mdai, other)},
	)
	document = _Document.from_text(
		"# Alpha\n\n---\n\n## X\n\n`@Known - Body`\n"
	)
	assert document.lint(context=context) == ()


def test_mdai_heading_targets_are_parsed_once_per_stem(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
	target = tmp_path / "Known.mdai"
	target.write_text("# Known\n\n---\n\n## Body\n\nhi\n", encoding="utf-8")
	calls: list[Path] = []
	original = _Document.from_path

	def tracking(cls: type, path: Path) -> object:
		calls.append(Path(path))
		return original(path)

	monkeypatch.setattr(_Document, "from_path", classmethod(tracking))
	context = _ResolutionContext(
		stems=frozenset({"Known"}),
		stem_paths={"Known": (target,)},
	)
	document = _Document.from_text(
		"# Alpha\n\n---\n\n## X\n\n`@Known - Body` and `@Known - Body`\n"
	)
	assert document.lint(context=context) == ()
	assert calls == [target]


def test_level_wise_skip_placeholder_does_not_resolve(tmp_path: Path) -> None:
	context = _mdai_heading_context(
		tmp_path, stem="Known", mdai_body="## Body\n\n#### Fourth\n\nvalue\n"
	)
	document = _Document.from_text(
		"# Alpha\n\n---\n\n## X\n\n`@Known - Body - Placeholder - Fourth`\n"
	)
	findings = document.lint(context=context)
	assert [f.code for f in findings] == ["concept-reference-heading-missing"]


def test_non_canonical_form_points_at_the_first_source_difference() -> None:
	crlf = _Document.from_text("# Alpha\r\n\r\n---\r\n")
	findings = crlf.lint(context=_ResolutionContext(stems=frozenset()))
	assert [finding.code for finding in findings] == ["non-canonical-form"]
	assert findings[0].severity == "error"
	assert findings[0].span.start_line == 1

	clipped = "# Alpha\n\n---"
	clipped_doc = _Document.from_text(clipped)
	clipped_findings = clipped_doc.lint(
		context=_ResolutionContext(stems=frozenset())
	)
	assert [finding.code for finding in clipped_findings] == ["non-canonical-form"]
	assert clipped_findings[0].span.start_line == len(clipped.splitlines())


def test_a_canonical_file_has_no_canonical_form_finding() -> None:
	document = _Document.from_text("# Alpha\n\n---\n\n## Foo-Bar\n\nbody\n")
	assert document.lint(context=_ResolutionContext(stems=frozenset())) == ()


def test_missing_h2_separator_is_reported_on_the_source_line() -> None:
	source = "# Alpha\n\n---\n\n## One\n\na\n## Two\n\nb\n"
	document = _Document.from_text(source)
	findings = document.lint(context=_ResolutionContext(stems=frozenset()))
	missing = [f for f in findings if f.code == "heading-missing-separator"]
	assert len(missing) == 1
	assert missing[0].span.start_line == source.splitlines().index("## Two") + 1
	assert missing[0].span.start_line != document.get_mdai_heading("Two").line
	assert any(f.code == "non-canonical-form" for f in findings)


def test_a_separator_not_followed_by_an_h2_is_stray() -> None:
	context = _ResolutionContext(stems=frozenset())
	trailing = "# Alpha\n\n---\n\n## One\n\nbody\n\n---\n"
	findings = _Document.from_text(trailing).lint(context=context)
	stray = [f for f in findings if f.code == "separator-stray"]
	assert len(stray) == 1
	assert stray[0].span.start_line == len(trailing.splitlines())

	middle = "# Alpha\n\n---\n\n## One\n\nbody\n\n---\n\ntext\n"
	middle_findings = _Document.from_text(middle).lint(context=context)
	assert any(f.code == "separator-stray" for f in middle_findings)


def test_text_ahead_of_the_first_h2_is_untitled_body() -> None:
	context = _ResolutionContext(stems=frozenset())
	source = _MALFORMED["leading prose"]
	document = _Document.from_text(source)
	findings = document.lint(context=context)
	assert [f.code for f in findings] == ["body-untitled-text"]
	assert findings[0].severity == "error"
	line = source.splitlines().index("untitled prose") + 1
	assert (findings[0].span.start_line, findings[0].span.end_line) == (line, line)

	only = _Document.from_text("# Alpha\n\n---\n\none\ntwo\n")
	only_findings = only.lint(context=context)
	assert [f.code for f in only_findings] == ["body-untitled-text"]
	assert (
		only_findings[0].span.start_line, only_findings[0].span.end_line
	) == (5, 6)

	document.mdai_file_title = "Renamed"
	moved = document.lint(context=context)
	assert [f.code for f in moved] == ["body-untitled-text"]
	assert moved[0].span.start_line == document.blocks[0].line

	document.blocks[0].remove()
	assert document.lint(context=context) == ()


def test_an_mdai_heading_with_no_h2_above_it_is_untitled_body() -> None:
	context = _ResolutionContext(stems=frozenset())
	source = _MALFORMED["orphan mdai heading"]
	document = _Document.from_text(source)
	findings = document.lint(context=context)
	assert [f.code for f in findings] == ["body-untitled-text"]
	assert findings[0].severity == "error"
	assert "'Orphan'" in findings[0].message
	line = source.splitlines().index("### Orphan") + 1
	assert (findings[0].span.start_line, findings[0].span.end_line) == (line, line)

	both = _Document.from_text("# Alpha\n\n---\n\nprose\n\n### Orphan\n\nbody\n")
	assert [f.code for f in both.lint(context=context)] == [
		"body-untitled-text",
		"body-untitled-text",
	]

	nested = _Document.from_text(_CONFORMING["skipped level"])
	assert nested.lint(context=context) == ()


def test_the_no_lint_directive_is_not_untitled_body() -> None:
	document = _Document.from_text(
		"# Alpha\n\n---\n\n<!-- mdai-no-lint -->\n\n---\n\n## One\n\nbody\n"
	)
	document.no_lint = False
	findings = document.lint(context=_ResolutionContext(stems=frozenset()))
	assert all(f.code != "body-untitled-text" for f in findings)


def test_an_indented_dash_line_is_text_and_leaves_its_h2_unseparated() -> None:
	source = "# Alpha\n\n---\n\n## One\n\nbody\n\n   ---\n\n## Two\n\nb\n"
	findings = _Document.from_text(source).lint(context=_ResolutionContext(stems=frozenset()))
	line = source.splitlines().index("## Two") + 1
	assert [(f.code, f.span.start_line) for f in findings] == [
		("heading-missing-separator", line),
		("non-canonical-form", line),
	]


def test_preamble_boundary_fenced_and_h2_separators_are_not_stray() -> None:
	context = _ResolutionContext(stems=frozenset())
	for source in (
		"# Alpha\n\n---\n",
		"# Alpha\n\n---\n\n## One\n\nbody\n\n---\n\n## Two\n\nb\n",
		"# Alpha\n\n---\n\n## One\n\n```\n---\n```\n",
	):
		findings = _Document.from_text(source).lint(context=context)
		assert all(f.code != "separator-stray" for f in findings)


def test_an_unclosed_fence_is_an_error_on_its_opening_line() -> None:
	context = _ResolutionContext(stems=frozenset())
	source = _MALFORMED["unterminated fence"]
	findings = _Document.from_text(source).lint(context=context)
	unclosed = [f for f in findings if f.code == "fence-unclosed"]
	assert len(unclosed) == 1
	assert unclosed[0].severity == "error"
	assert unclosed[0].span.start_line == source.splitlines().index("```") + 1

	# A shorter run cannot close a longer one, so the outer fence stays open.
	longer = "# Alpha\n\n---\n\n## One\n\n````\ntext\n```\n"
	assert [
		(f.code, f.span.start_line)
		for f in _Document.from_text(longer).lint(context=context)
		if f.code == "fence-unclosed"
	] == [("fence-unclosed", 7)]


def test_a_closed_fence_is_not_unclosed() -> None:
	context = _ResolutionContext(stems=frozenset())
	for source in (
		_CONFORMING["fenced block"],
		"# Alpha\n\n---\n\n## One\n\n````\n```\ninner\n```\n````\n",
		"# Alpha\n\n---\n\n## One\n\n```python\ncode\n`````\n",
	):
		findings = _Document.from_text(source).lint(context=context)
		assert all(f.code != "fence-unclosed" for f in findings)


def test_an_unclosed_fence_inside_an_mdai_fence_is_judged_there() -> None:
	document = _Document.from_text(
		"# Alpha\n\n---\n\n## Format\n\n````mdai\n## One\n\n```\nopen\n````\n"
	)
	findings = document.lint(context=_ResolutionContext(stems=frozenset()))
	assert [(f.code, f.span.start_line) for f in findings] == [
		("fence-unclosed", 10),
	]


def test_an_h1_in_the_mdai_body_is_an_error_and_stays_text() -> None:
	context = _ResolutionContext(stems=frozenset())
	source = _MALFORMED["h1 in body"]
	document = _Document.from_text(source)
	findings = document.lint(context=context)
	assert [(f.code, f.severity) for f in findings] == [("heading-h1-in-body", "error")]
	line = source.splitlines().index("# Second H1") + 1
	assert (findings[0].span.start_line, findings[0].span.end_line) == (line, line)
	assert "# Second H1" in document.get_mdai_heading("One").mdai_heading_body_text_lines

	untitled = _Document.from_text("# Alpha\n\n---\n\n# Stray\n\n---\n\n## One\n\nbody\n")
	assert sorted(f.code for f in untitled.lint(context=context)) == [
		"body-untitled-text",
		"heading-h1-in-body",
	]


def test_the_title_a_fenced_h1_and_an_h7_are_not_an_h1_in_the_mdai_body() -> None:
	context = _ResolutionContext(stems=frozenset())
	for source in (
		"# Alpha\n\n---\n\n## One\n\n```\n# Shown\n```\n",
		_MALFORMED["unsupported h7"],
		"# Alpha\n\n---\n\n## One\n\n```mdai\n# Whole\n\n---\n\n## Body\n\ntext\n```\n",
	):
		findings = _Document.from_text(source).lint(context=context)
		assert all(f.code != "heading-h1-in-body" for f in findings)


def test_an_h1_in_the_mdai_body_of_an_mdai_fence_is_judged_there() -> None:
	assert _fence_lint("# Title\n\n---\n\n## One\n\n# Again\n") == [
		("heading-h1-in-body", 14),
	]
	assert _fence_lint("## One\n\n# Again\n") == [("heading-h1-in-body", 10)]


def test_duplicate_mdai_heading_lines_follow_the_source_when_render_drifts() -> None:
	source = "# Alpha\n\n---\n\n## Same\n\na\n## SAME\n\nb\n"
	document = _Document.from_text(source)
	findings = document.lint(context=_ResolutionContext(stems=frozenset()))
	duplicate = next(f for f in findings if f.code == "heading-duplicate")
	source_line = source.splitlines().index("## SAME") + 1
	assert duplicate.span.start_line == source_line
	same = [
		mdai_body_section for mdai_body_section in document.mdai_body_sections if mdai_body_section.mdai_heading == "SAME"
	]
	assert duplicate.span.start_line != same[0].line


def test_preamble_extra_span_stays_on_the_source_lines() -> None:
	source = "# Alpha\n\n\nline one\nline two\n\n---\n"
	document = _Document.from_text(source)
	findings = document.lint(context=_ResolutionContext(stems=frozenset()))
	extra = next(f for f in findings if f.code == "preamble-extra-content")
	assert extra.span.start_line == source.splitlines().index("line one") + 1
	assert extra.span.end_line == source.splitlines().index("line two") + 1


def test_address_delimiter_in_an_mdai_heading_is_an_error_and_a_hyphen_is_not() -> None:
	context = _ResolutionContext(stems=frozenset())
	h1 = _Document.from_text("# Left - Right\n\n---\n")
	h1_findings = h1.lint(context=context)
	assert [f.code for f in h1_findings] == ["heading-address-delimiter"]
	assert h1_findings[0].span.start_line == 1

	source = "# Alpha\n\n---\n\n## Foo - Bar\n\nbody\n"
	section = _Document.from_text(source)
	mdai_heading_findings = section.lint(context=context)
	assert [f.code for f in mdai_heading_findings] == ["heading-address-delimiter"]
	assert mdai_heading_findings[0].span.start_line == (
		source.splitlines().index("## Foo - Bar") + 1
	)


def test_concept_reference_lines_name_the_source_when_render_drifts() -> None:
	source = "# Alpha\n\n---\n\n## Body\n\n\n\n`@Missing`\n"
	document = _Document.from_text(source)
	findings = document.lint(context=_ResolutionContext(stems=frozenset()))
	broken = next(f for f in findings if f.code == "concept-reference-broken")
	source_line = source.splitlines().index("`@Missing`") + 1
	rendered_line = document.render().splitlines().index("`@Missing`") + 1
	assert source_line != rendered_line
	assert broken.span.start_line == source_line


def test_a_mutated_document_reports_the_current_line() -> None:
	document = _Document.from_text(
		"# Alpha\n\n---\n\n## One\n\nx\n\n---\n\n## Two\n\ny\n"
	)
	two = document.get_mdai_heading("Two")
	parsed_line = two.source_span.start_line
	document.get_mdai_heading("One").set_mdai_heading_body("a\nb\nc")
	two.set_mdai_heading_body("`@Missing`")
	assert two.line != parsed_line
	findings = document.lint(context=_ResolutionContext(stems=frozenset()))
	broken = next(f for f in findings if f.code == "concept-reference-broken")
	rendered_line = document.render().splitlines().index("`@Missing`") + 1
	assert broken.span.start_line == rendered_line
	assert broken.span.start_line != parsed_line
	assert all(f.code != "non-canonical-form" for f in findings)
	assert all(f.code != "heading-missing-separator" for f in findings)


def test_no_lint_suppresses_canonical_form() -> None:
	document = _Document.from_text(
		"# Alpha\r\n\r\n---\r\n\r\n<!-- mdai-no-lint -->\r\n"
	)
	assert document.no_lint is True
	assert document.lint(context=_ResolutionContext(stems=frozenset())) == ()


def test_a_created_document_is_not_measured_against_a_source_file() -> None:
	document = _Document.create(mdai_file_title="Alpha")
	assert document.lint(context=_ResolutionContext(stems=frozenset())) == ()


def test_resolution_context_widens_system_probe_records_to_every_listed_file() -> None:
	context = _build_resolution_context_from_probe([])
	# `Module Probe Cache Output.mdai` sits at the `@Grove` `@Folder - Root`, outside
	# `@System Probe`'s walk of the `@Cultivar - Ecosystem`, yet `from_stem`
	# resolves it -- so a context built from no `@System Probe - Record` still
	# widens to every file git lists. `py_bootstrap` refuses to start without it.
	assert "Module Probe Cache Output" in context.stems
	root_paths = context.stem_paths["Module Probe Cache Output"]
	assert root_paths
	assert all(path.suffix == ".mdai" for path in root_paths)


# --- `@Concept Reference` Reading ---------------------------------------------


def test_read_concept_reference_bare_stem_returns_the_canonical_document() -> None:
	rendered = _Document.read_concept_reference("Mdai File File Template")
	assert rendered.startswith("# Mdai File File Template\n")
	assert "Instructions" in rendered


def test_read_concept_reference_accepts_every_written_form() -> None:
	backticked = _Document.read_concept_reference("`@Mdai File File Template - Format`")
	bare_at = _Document.read_concept_reference("@Mdai File File Template - Format")
	bare = _Document.read_concept_reference("Mdai File File Template - Format")
	assert backticked == bare_at == bare
	assert "`@Mdai File Title`" in backticked


def test_read_concept_reference_returns_mdai_heading_body_text_only() -> None:
	direct = _Document.read_concept_reference("Mdai File File Template - Format")
	own_text = _Document.from_stem("Mdai File File Template").get_mdai_heading(
		"Format"
	).mdai_heading_body_text
	assert direct == own_text
	whole_doc = _Document.read_concept_reference("Mdai File File Template")
	assert direct in whole_doc
	assert direct != whole_doc


def test_read_concept_reference_required_false_returns_none_on_a_missing_mdai_heading() -> None:
	assert _Document.read_concept_reference(
		"Mdai File File Template - Absent", required=False
	) is None


def test_read_concept_reference_required_true_raises_on_a_missing_mdai_heading() -> None:
	with pytest.raises(_NotFound):
		_Document.read_concept_reference("Mdai File File Template - Absent")


def test_read_concept_reference_stem_absence_raises_regardless_of_required() -> None:
	with pytest.raises(_ResolutionAbsent):
		_Document.read_concept_reference("No Such Mdai Stem 4718")
	with pytest.raises(_ResolutionAbsent):
		_Document.read_concept_reference(
			"No Such Mdai Stem 4718", required=False
		)


def test_read_concept_reference_ambiguity_always_raises_regardless_of_required(
	monkeypatch: pytest.MonkeyPatch,
) -> None:
	fixture = _Document.from_text(
		"# Alpha\n\n---\n\n## Same\n\na\n\n---\n\n## SAME\n\nb\n"
	)
	monkeypatch.setattr(
		_Document, "from_stem", classmethod(lambda cls, stem: fixture)
	)
	with pytest.raises(_Ambiguous):
		_Document.read_concept_reference("Alpha - same")
	with pytest.raises(_Ambiguous):
		_Document.read_concept_reference("Alpha - same", required=False)


def test_read_concept_reference_publishes_literal_overloads() -> None:
	source = Path(mdai_file_py_module.__file__).read_text(encoding="utf-8")
	published: list[str] = []
	for node in ast.walk(ast.parse(source)):
		if not isinstance(node, ast.FunctionDef) or node.name != "read_concept_reference":
			continue
		decorated = any(
			isinstance(item, ast.Name) and item.id == "overload"
			for item in node.decorator_list
		)
		if not decorated:
			continue
		published.append(ast.unparse(node.args))
	assert len(published) == 2
	assert any("Literal[True]" in signature for signature in published)
	assert any("Literal[False]" in signature for signature in published)


def test_required_addresses_publish_literal_overloads() -> None:
	source = Path(mdai_file_py_module.__file__).read_text(encoding="utf-8")
	published: list[str] = []
	for node in ast.walk(ast.parse(source)):
		if not isinstance(node, ast.FunctionDef) or node.name != "get_mdai_heading":
			continue
		decorated = any(
			isinstance(item, ast.Name) and item.id == "overload"
			for item in node.decorator_list
		)
		if not decorated:
			continue
		published.append(ast.unparse(node.args))
	assert len(published) == 2
	assert any("Literal[True]" in signature for signature in published)
	assert any("Literal[False]" in signature for signature in published)


# --- One public import carries the whole supported surface --------------------


def test_one_public_import_carries_the_whole_supported_surface() -> None:
	for name in [
		"MDAI_SUFFIX",
		"MdaiFile",
		"MdaiHeadingNode",
		"MdaiTextBlock",
		"MdaiBlock",
		"MdaiTable",
		"MdaiRow",
		"MdaiColumnValue",
		"MdaiKeyLine",
		"MdaiFinding",
		"MdaiSourceSpan",
		"MdaiResolutionContext",
		"MdaiError",
		"MdaiNotFoundError",
		"MdaiAmbiguousAddressError",
		"MdaiResolutionError",
		"MdaiResolutionAbsentError",
		"MdaiResolutionCollisionError",
		"MdaiDetachedError",
		"MdaiOwnershipError",
		"MdaiWriteConflictError",
		"NO_LINT_DIRECTIVE",
		"NO_LINT_CONCEPT_REFERENCE_DIRECTIVE",
	]:
		assert hasattr(mdai_file_py_module, name), name
	assert {
		"from_text",
		"from_path",
		"from_stem",
		"create",
		"render",
		"write",
		"lint",
		"read_concept_reference",
		"get_mdai_heading",
		"set_mdai_body",
		"mdai_table",
		"key_block",
	} <= set(dir(mdai_file_py_module.MdaiFile))


def test_the_old_public_surface_is_gone() -> None:
	for name in [
		"HeadingPath",
		"MdaiBody",
		"MdaiBodySection",
		"MdaiHeader",
		"render_section",
		"render_document",
		"resolve_concept_reference",
	]:
		assert not hasattr(mdai_file_py_module, name), name
	for name in [
		"parse",
		"writeToFile",
		"get_title",
		"get_definition",
		"get_content_section",
		"mdai_body",
		"mdai_header",
		"lint_errors",
	]:
		assert name not in set(dir(mdai_file_py_module.MdaiFile)), name
	assert all(
		isinstance(mdai_table, mdai_file_py_module.MdaiTable)
		for mdai_table in _Document.from_text(
			"# T\n\n---\n\n## Members Table\n\n### Alice\n\n#### Role\n\nlead\n"
		).mdai_tables
	)


# --- Import shape -------------------------------------------------------------

# Importing `MDAI_SUFFIX` runs no subprocess, and initializes neither the parser nor
# `@Grove Version Control`. `concept_py_module` imports without pulling in `@Grove Version Control`.
#
# Python has no partial import, so the constant's import executes the whole
# `@Mdai File Py Module` — "initializes" is therefore read as *runs work*, and the probe
# below makes that literal by refusing every subprocess for the duration of
# the import. `concept_py_module` reads each `@Facet` from `git
# ls-files` at import time and is not the surface the law is about; the
# surface the law is about is `@Grove Version Control`'s, which the probe asserts stays unloaded.

_IMPORT_PROBE = """
import subprocess
import sys


def _forbidden(*args, **kwargs):
	raise AssertionError(f"a subprocess ran during import: {{args!r}}")


import py_bootstrap

{guard}
{import_line}
{unguard}
print(repr(sorted(
	name for name in sys.modules
	if name.endswith("_py_module") or name.endswith("_py_script")
)))
"""


def _import_probe(import_line: str, *, forbid_subprocess: bool) -> list[str]:
	guard = unguard = ""
	if forbid_subprocess:
		guard = (
			"_real_run, _real_popen = subprocess.run, subprocess.Popen\n"
			"subprocess.run = subprocess.Popen = _forbidden"
		)
		unguard = "subprocess.run, subprocess.Popen = _real_run, _real_popen"
	source = _IMPORT_PROBE.format(
		guard=guard, import_line=import_line, unguard=unguard
	)
	completed = subprocess.run(
		[sys.executable, "-c", source],
		capture_output=True,
		text=True,
		encoding="utf-8",
		cwd=str(Path(py_bootstrap.GROVE_FOLDER_ROOT)),
	)
	assert completed.returncode == 0, completed.stderr
	return ast.literal_eval(completed.stdout.strip())


def test_importing_the_suffix_initializes_neither_the_parser_nor_grove_version_control() -> None:
	loaded = _import_probe(
		"from mdai_file_py_module import MDAI_SUFFIX", forbid_subprocess=True
	)
	assert "mdai_file_py_module" in loaded
	assert "grove_version_control_py_module" not in loaded
	assert "system_probe_py_module" not in loaded
	assert "concept_py_module" not in loaded


def test_concept_imports_without_pulling_in_grove_version_control() -> None:
	loaded = _import_probe("import concept_py_module", forbid_subprocess=False)
	assert "concept_py_module" in loaded
	assert "mdai_file_py_module" in loaded
	assert "grove_version_control_py_module" not in loaded


def test_the_suffix_is_the_one_the_ecosystem_uses() -> None:
	assert mdai_file_py_module.MDAI_SUFFIX == ".mdai"
	assert not hasattr(mdai_element_py_module, "MDAI_SUFFIX")


# --- Every tracked .mdai file ----------------------------------------------
#
# The round-trip over every tracked `.mdai` file lands standing so `@Py Gate`'s pytest holds
# the two render laws. Scope is `git ls-files -- "*.mdai"`; raw bytes;
# strict UTF-8; no newline translation and no normalization. One
# `@System Probe` run
# builds one `MdaiResolutionContext` through `@Mdai Linter`'s
# `from_system_probe_records` door and injects it into every file's `lint`.
# Law three (structural stability) stays with the suite above.


def _tracked_mdai_relpaths() -> tuple[str, ...]:
	completed = subprocess.run(
		["git", "ls-files", "--", "*.mdai"],
		cwd=str(py_bootstrap.GROVE_FOLDER_ROOT),
		capture_output=True,
		text=True,
		encoding="utf-8",
		check=True,
	)
	return tuple(
		line.replace("\\", "/")
		for line in completed.stdout.splitlines()
		if line
	)


_TrackedMdaiFile = tuple[str, bytes, _Document, str]
_TrackedMdai = tuple[_ResolutionContext, tuple[_TrackedMdaiFile, ...]]


@pytest.fixture(scope="module")
def _tracked_mdai() -> _TrackedMdai:
	import system_probe_py_module

	relpaths = _tracked_mdai_relpaths()
	assert relpaths, "git ls-files returned no tracked .mdai files"
	system_probe_records = system_probe_py_module.probe_system()["system_probe_records"]
	context = _build_resolution_context_from_probe(system_probe_records)
	root = py_bootstrap.GROVE_FOLDER_ROOT
	files: list[_TrackedMdaiFile] = []
	for relpath in relpaths:
		raw = (root / relpath).read_bytes()
		document = _Document.from_text(raw.decode("utf-8"))
		files.append((relpath, raw, document, document.render()))
	return context, tuple(files)


def test_every_tracked_mdai_file_reaches_its_canonical_fixed_point(
	_tracked_mdai: _TrackedMdai,
) -> None:
	_context, files = _tracked_mdai
	failures = [
		relpath
		for relpath, _raw, _document, canonical in files
		if _Document.from_text(canonical).render() != canonical
	]
	assert failures == [], (
		"general fixed point failed for "
		+ f"{len(failures)} tracked .mdai file(s):\n"
		+ "\n".join(failures)
	)


def test_finding_free_directive_free_tracked_mdai_files_round_trip_exact_bytes(
	_tracked_mdai: _TrackedMdai,
) -> None:
	context, files = _tracked_mdai
	failures = [
		relpath
		for relpath, raw, document, canonical in files
		if (
			not document.no_lint
			and not document.lint(context=context)
			and canonical.encode("utf-8") != raw
		)
	]
	assert failures == [], (
		"conforming identity failed for "
		+ f"{len(failures)} finding-free directive-free "
		+ ".mdai file(s):\n"
		+ "\n".join(failures)
	)


# --- Shared parse fixture ----------------------------------------------------


_PARSE_FIXTURE = Path(__file__).resolve().parent / "Mdai Parse Fixture.json"


def _fixture_mdai_heading_node(node: _MdaiHeadingNode) -> dict:
	if node.source_span is None:
		raise AssertionError(f"{node.mdai_heading!r} has no source span")
	mdai_heading_body_text = "\n".join(node.mdai_heading_body_text_lines)
	return {
		"level": node.level,
		"mdai_heading": node.mdai_heading,
		"line": node.source_span.start_line - 1,
		"mdai_heading_body_text": mdai_heading_body_text if mdai_heading_body_text else None,
		"mdai_headings": [_fixture_mdai_heading_node(child) for child in node.mdai_headings],
	}


def _fixture_view(document: _Document) -> dict:
	return {
		"mdai_file_title": document.mdai_file_title,
		"definition": document.definition,
		"mdai_body_sections": [_fixture_mdai_heading_node(mdai_body_section) for mdai_body_section in document.mdai_body_sections],
	}


def _load_parse_fixture() -> list[dict]:
	payload = json.loads(_PARSE_FIXTURE.read_text(encoding="utf-8"))
	cases = payload["cases"]
	if not isinstance(cases, list) or not cases:
		raise AssertionError("parse fixture cases must be a non-empty list")
	return cases


_PARSE_CASES = _load_parse_fixture()


@pytest.mark.parametrize(
	"case",
	_PARSE_CASES,
	ids=[case["name"] for case in _PARSE_CASES],
)
def test_shared_parse_fixture_matches_the_document_parse(case: dict) -> None:
	document = _Document.from_text(case["text"])
	assert _fixture_view(document) == {
		"mdai_file_title": case["mdai_file_title"],
		"definition": case["definition"],
		"mdai_body_sections": case["mdai_body_sections"],
	}


def test_upsert_mdai_table_finds_an_existing_one_whatever_its_case() -> None:
	document = _Document.create(mdai_file_title="T")
	mdai_table = document.upsert_mdai_table("Things Table")
	assert document.upsert_mdai_table("things table").mdai_heading == mdai_table.mdai_heading
	assert len(document.mdai_tables) == 1
	with pytest.raises(ValueError):
		document.upsert_mdai_table("other table")


def test_an_mdai_heading_carrying_its_hashes_is_refused() -> None:
	document = _Document.create(mdai_file_title="T")
	with pytest.raises(ValueError, match="without its hashes"):
		document.append_mdai_heading("## Hash")
	assert document.append_mdai_heading("#hashtag").mdai_heading == "#hashtag"


def test_before_never_names_the_upsert_target_itself() -> None:
	document = _Document.create(mdai_file_title="T")
	document.append_mdai_heading("Plain", mdai_heading_body="x")
	mdai_table = document.upsert_mdai_table("Things Table")
	mdai_table.upsert_row("One")
	with pytest.raises(ValueError, match="target itself"):
		document.upsert_mdai_heading("Plain", mdai_heading_body="y", before="Plain")
	with pytest.raises(ValueError, match="target itself"):
		document.upsert_mdai_table("Things Table", before="Things Table")
	with pytest.raises(ValueError, match="target itself"):
		mdai_table.upsert_row("One", before="One")

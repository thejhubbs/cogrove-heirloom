import mdai_element_py_module

_H3_ENDING_IN_A_BACKTICKED_H2 = "### Begin `## Passes`"
_H3_WITH_A_BACKTICKED_H2_INSIDE = (
	"### Loop Freely Through `## Passes` Until Satisfied"
)


def _flatten(tokens: tuple[object, ...]) -> list[str]:
	out: list[str] = []
	for token in tokens:
		if isinstance(token, mdai_element_py_module.ScannedText):
			out.extend(token.lines)
		elif isinstance(token, mdai_element_py_module.ScannedMdaiHeading):
			out.append("#" * token.level + " " + token.mdai_heading)
		elif isinstance(token, mdai_element_py_module.ScannedMdaiSeparator):
			out.append("---")
	return out


# --- `@Mdai Heading` tokens --------------------------------------------------


def test_scan_mdai_heading_token_reads_level_from_leading_hash_run() -> None:
	assert mdai_element_py_module.scan_mdai_heading_token("## Title") == (2, "Title")
	assert mdai_element_py_module.scan_mdai_heading_token("###### Deep") == (6, "Deep")


def test_scan_mdai_heading_token_preserves_a_hash_at_every_level() -> None:
	for level in range(1, 7):
		prefix = "#" * level
		line = f"{prefix} Title with #hashtag and #another #{level}"
		assert mdai_element_py_module.scan_mdai_heading_token(line) == (
			level,
			f"Title with #hashtag and #another #{level}",
		)


def test_scan_mdai_heading_token_preserves_a_hash_at_the_start() -> None:
	assert mdai_element_py_module.scan_mdai_heading_token("## #1 Priority") == (
		2,
		"#1 Priority",
	)


def test_scan_mdai_heading_token_reads_seven_or_more_hashes_as_text() -> None:
	assert mdai_element_py_module.scan_mdai_heading_token("####### Seven") is None
	assert mdai_element_py_module.scan_mdai_heading_token("######## Eight") is None


def test_scan_mdai_elements_keeps_an_h7_line_in_its_text_run() -> None:
	lines = ["## A", "text", "####### deep", "more"]
	tokens = mdai_element_py_module.scan_mdai_elements(lines)
	assert [type(token).__name__ for token in tokens] == ["ScannedMdaiHeading", "ScannedText"]
	assert _flatten(tokens) == lines


def test_scan_mdai_heading_token_rejects_missing_space() -> None:
	assert mdai_element_py_module.scan_mdai_heading_token("##NoSpace") is None


def test_scan_mdai_heading_token_rejects_every_other_line() -> None:
	assert mdai_element_py_module.scan_mdai_heading_token("plain text") is None
	assert mdai_element_py_module.scan_mdai_heading_token("") is None
	assert mdai_element_py_module.scan_mdai_heading_token("   # Indented") is None


def test_scan_mdai_heading_token_reads_an_h3_that_names_an_h2_in_backticks() -> None:
	assert mdai_element_py_module.scan_mdai_heading_token(
		_H3_ENDING_IN_A_BACKTICKED_H2
	) == (3, "Begin `## Passes`")
	assert mdai_element_py_module.scan_mdai_heading_token(
		_H3_WITH_A_BACKTICKED_H2_INSIDE
	) == (3, "Loop Freely Through `## Passes` Until Satisfied")


def test_the_mangling_content_header_parser_has_no_py_module_left() -> None:
	assert not hasattr(mdai_element_py_module, "_parse_content_header_line")


# --- Scanner boundaries ------------------------------------------------------


def test_scan_mdai_elements_keeps_fenced_mdai_heading_and_separator_as_text() -> None:
	lines = [
		"before",
		"```",
		"## Not Structural",
		"---",
		"```",
		"after",
	]
	tokens = mdai_element_py_module.scan_mdai_elements(lines)
	assert not any(
		isinstance(t, mdai_element_py_module.ScannedMdaiHeading) for t in tokens
	)
	assert not any(
		isinstance(t, mdai_element_py_module.ScannedMdaiSeparator) for t in tokens
	)
	assert _flatten(tokens) == lines


def test_step_fence_opens_on_three_or_more_backticks() -> None:
	step = mdai_element_py_module.step_fence
	assert step("```", open_run=0) == 3
	assert step("````mdai", open_run=0) == 4
	assert step("``", open_run=0) == 0
	assert step("text ```", open_run=0) == 0


def test_step_fence_closes_only_on_a_bare_run_at_least_as_long() -> None:
	step = mdai_element_py_module.step_fence
	assert step("````", open_run=4) == 0
	assert step("`````  ", open_run=4) == 0
	assert step("```", open_run=4) == 4
	assert step("````mdai", open_run=4) == 4
	assert step("## Heading", open_run=3) == 3


def test_scan_mdai_elements_keeps_a_nested_fence_inside_its_holder() -> None:
	lines = [
		"## Body",
		"````",
		"```",
		"## Inner",
		"```",
		"## Still Fenced",
		"````",
		"## After",
	]
	mdai_headings = [
		token.mdai_heading
		for token in mdai_element_py_module.scan_mdai_elements(lines)
		if isinstance(token, mdai_element_py_module.ScannedMdaiHeading)
	]
	assert mdai_headings == ["Body", "After"]


def test_scan_mdai_elements_unterminated_fence_stays_text() -> None:
	lines = [
		"before",
		"```",
		"## Still Not Structural",
		"---",
	]
	tokens = mdai_element_py_module.scan_mdai_elements(lines)
	assert not any(
		isinstance(t, mdai_element_py_module.ScannedMdaiHeading) for t in tokens
	)
	assert not any(
		isinstance(t, mdai_element_py_module.ScannedMdaiSeparator) for t in tokens
	)
	assert _flatten(tokens) == lines


def test_scan_mdai_elements_domain_divider_is_not_structural() -> None:
	lines = [
		"first paragraph",
		"---",
		"second paragraph, not an H2",
	]
	tokens = mdai_element_py_module.scan_mdai_elements(lines)
	assert not any(
		isinstance(t, mdai_element_py_module.ScannedMdaiSeparator) for t in tokens
	)
	assert _flatten(tokens) == lines


def test_scan_mdai_elements_structural_separator_survives_missing_blank() -> None:
	lines = [
		"content",
		"---",
		"## Next Section",
		"body",
	]
	tokens = mdai_element_py_module.scan_mdai_elements(lines)
	separators = [
		t for t in tokens if isinstance(t, mdai_element_py_module.ScannedMdaiSeparator)
	]
	assert separators == [mdai_element_py_module.ScannedMdaiSeparator(line_index=1)]
	mdai_headings = [
		t for t in tokens if isinstance(t, mdai_element_py_module.ScannedMdaiHeading)
	]
	assert mdai_headings == [
		mdai_element_py_module.ScannedMdaiHeading(level=2, mdai_heading="Next Section", line_index=2)
	]
	assert _flatten(tokens) == lines


def test_scan_mdai_elements_reads_an_indented_dash_line_as_text() -> None:
	lines = ["text", "", "   ---", "", "## Next"]
	tokens = mdai_element_py_module.scan_mdai_elements(lines)
	assert not any(
		isinstance(t, mdai_element_py_module.ScannedMdaiSeparator) for t in tokens
	)
	assert _flatten(tokens) == lines


def test_scan_mdai_elements_handles_missing_h2_separators() -> None:
	lines = [
		"## First",
		"body one",
		"### Nested",
		"body two",
	]
	tokens = mdai_element_py_module.scan_mdai_elements(lines)
	assert not any(
		isinstance(t, mdai_element_py_module.ScannedMdaiSeparator) for t in tokens
	)
	mdai_headings = [
		t for t in tokens if isinstance(t, mdai_element_py_module.ScannedMdaiHeading)
	]
	assert [(h.level, h.mdai_heading) for h in mdai_headings] == [(2, "First"), (3, "Nested")]
	assert _flatten(tokens) == lines


def test_scan_mdai_elements_parses_an_h3_that_names_an_h2_in_backticks_as_h3() -> None:
	lines = [
		_H3_ENDING_IN_A_BACKTICKED_H2,
		"",
		_H3_WITH_A_BACKTICKED_H2_INSIDE,
	]
	tokens = mdai_element_py_module.scan_mdai_elements(lines)
	mdai_headings = [
		t for t in tokens if isinstance(t, mdai_element_py_module.ScannedMdaiHeading)
	]
	assert [(h.level, h.mdai_heading) for h in mdai_headings] == [
		(3, "Begin `## Passes`"),
		(3, "Loop Freely Through `## Passes` Until Satisfied"),
	]


def test_the_fence_blind_h2_splitter_has_no_py_module_left() -> None:
	assert not hasattr(mdai_element_py_module, "MdaiBody")


def test_the_suffix_constant_moved_to_mdai_file_py_module() -> None:
	assert not hasattr(mdai_element_py_module, "MDAI_SUFFIX")

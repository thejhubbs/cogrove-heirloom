import mdai_gate_py_module
import quality_gate_py_module


def _payload(**overrides: object) -> dict:
	return {
		"finding_count": 0,
		"findings_by_path": {},
		"stem_collisions": {},
		"hyphenated_stems": {},
		"concept_graph_problems": [],
		"concept_shell_problems": [],
		**overrides,
	}


def test_each_finding_of_a_file_keeps_its_place_code_and_severity() -> None:
	finding = {
		"code": "concept-reference-broken",
		"severity": "error",
		"message": "`@Shelf` names nothing",
		"start_line": 4,
		"end_line": 4,
	}
	assert mdai_gate_py_module._findings(_payload(findings_by_path={"Store/Book.mdai": [finding]})) == [
		quality_gate_py_module.Finding(path="Store/Book.mdai", **finding)
	]


def test_a_stem_collision_is_shown_on_each_file_that_shares_the_stem() -> None:
	payload = _payload(stem_collisions={"Book": {"Store": ["Store/Book.mdai"], "Shelf": ["Shelf/Book.mdai"]}})
	findings = mdai_gate_py_module._findings(payload)
	assert [(finding.path, finding.code) for finding in findings] == [
		("Store/Book.mdai", "ecosystem-stem-collision"),
		("Shelf/Book.mdai", "ecosystem-stem-collision"),
	]
	assert findings[0].message.startswith('Stem "Book" is shared by 2 files')


def test_a_hyphenated_stem_and_each_graph_and_shell_problem_name_their_files() -> None:
	payload = _payload(
		hyphenated_stems={"Book-End": {"Store": ["Store/Book-End.mdai"]}},
		concept_graph_problems=[{"sentence": "declared twice", "paths": ["Store/Shelf.mdai"]}],
		concept_shell_problems=[{"sentence": "missing `@Promise Facet`", "paths": ["Store/Cart.mdai"]}],
	)
	assert [(finding.path, finding.code, finding.severity) for finding in mdai_gate_py_module._findings(payload)] == [
		("Store/Book-End.mdai", "ecosystem-stem-hyphenated", "error"),
		("Store/Shelf.mdai", "ecosystem-concept-graph", "error"),
		("Store/Cart.mdai", "ecosystem-concept-shell", "error"),
	]


def test_the_linter_is_fast() -> None:
	assert [(check.name, check.tier) for check in mdai_gate_py_module.checks()] == [("Mdai Linter", "fast")]

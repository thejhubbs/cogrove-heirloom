import concept_reference_py_module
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


def test_the_gate_names_every_claim_even_without_a_reference_or_an_enclosing_cultivar() -> None:
	records = [
		{"path": "Store/Book.mdai", "facet": "promise_facet", "cultivar": "Store"},
		{"path": "Book.mdai", "facet": "promise_facet", "cultivar": None},
		{"path": "Book Charter.mdai", "facet": "charter", "cultivar": None},
		{"path": "Store/Book Charter.mdai", "facet": "promise_facet", "cultivar": "Store"},
		{"path": "Store/Other/Book.mdai", "facet": "promise_facet", "cultivar": "Store"},
		{"path": "Shelf/Book.mdai", "facet": "promise_facet", "cultivar": "Shelf"},
		{"path": "Store/package.json", "facet": "asset", "cultivar": "Store"},
		{"path": "package.json", "facet": "asset", "cultivar": None},
	]
	expected = {
		"Book": ["Book.mdai", "Shelf/Book.mdai", "Store/Book.mdai", "Store/Other/Book.mdai"],
		"Book Charter": ["Book Charter.mdai", "Store/Book Charter.mdai"],
	}
	for order in (records, records[::-1]):
		collisions = concept_reference_py_module.stem_collisions(order)
		assert collisions == expected
		findings = mdai_gate_py_module._findings(_payload(stem_collisions=collisions))
		assert [(finding.path, finding.code) for finding in findings] == [
			(path, "ecosystem-stem-collision") for paths in expected.values() for path in paths
		]
		for finding in findings:
			paths = next(paths for paths in expected.values() if finding.path in paths)
			assert all(path in finding.message for path in paths)


def test_a_hyphenated_stem_and_each_graph_and_shell_problem_name_their_files() -> None:
	payload = _payload(
		hyphenated_stems={"Book-End": ["Store/Book-End.mdai"]},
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


def test_a_hyphenated_name_is_reported_for_each_promise_facet() -> None:
	records = [
		{"path": "Store/Book-End.mdai", "facet": "promise_facet", "cultivar": "Store"},
		{"path": "Book-End.mdai", "facet": "promise_facet", "cultivar": None},
		{"path": "Book-End Charter.mdai", "facet": "charter", "cultivar": None},
		{"path": "Book.mdai", "facet": "promise_facet", "cultivar": "Shelf"},
	]
	assert concept_reference_py_module.hyphenated_stems(records) == {
		"Book-End": ["Book-End.mdai", "Store/Book-End.mdai"],
	}

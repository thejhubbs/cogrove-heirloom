from pathlib import Path

import pytest

import check_for_forbidden_words_py_module
import cogrove_gate_py_module
import quality_gate_py_module
import version_control_py_module


def _write(path: Path, *, text: str) -> str:
	path.parent.mkdir(parents=True, exist_ok=True)
	path.write_text(text, encoding="utf-8")
	return path.as_posix()


def _dependency(root: Path, *, cultivar: str, depends: list[str]) -> dict:
	lines = [f"# {cultivar} Dependency", "", "---", "", "## Dependencies", ""]
	lines += [f"### `@{name}`\n" for name in depends]
	path = _write(root / f"{cultivar}/{cultivar} Dependency.mdai", text="\n".join(lines))
	return {
		"cultivar": cultivar,
		"path": path,
		"facet": "spec",
		"facet_chain": ["spec"],
		"parent_concept": "Dependency",
		"concept_kind": "instance",
	}


def _file(
	root: Path,
	*,
	cultivar: str,
	name: str,
	text: str = "",
	facet: str = "spec",
	facet_chain: list[str] | None = None,
	concept_chain: list[str] | None = None,
) -> dict:
	# Absolute paths: the gate joins the path of each `@System Probe - Record` onto the `@Grove` `@Folder - Root`.
	path = _write(root / f"{cultivar}/{name}", text=text)
	return {
		"cultivar": cultivar,
		"path": path,
		"facet": facet,
		"facet_chain": facet_chain or [facet],
		"concept_chain": concept_chain or [],
	}


def _store(root: Path) -> list[dict]:
	return [
		_dependency(root, cultivar="App", depends=["Base"]),
		_dependency(root, cultivar="Base", depends=["Store"]),
		_file(root, cultivar="Base", name="Base.mdai", text="# Base\n"),
		_file(root, cultivar="Store", name="Store Shelf.mdai", text="# Store Shelf\n"),
	]


def test_a_concept_reference_counts_and_nothing_links_through(tmp_path: Path) -> None:
	system_probe_records = _store(tmp_path) + [
		_file(
			tmp_path,
			cultivar="App",
			name="Reader.mdai",
			text="# Reader\n\nUses `@Base` and `@Store Shelf - Rows`, and `@Missing`.\n",
		),
	]
	findings = cogrove_gate_py_module._use_findings(system_probe_records)
	assert [(finding.path, finding.start_line, finding.code) for finding in findings] == [
		(system_probe_records[-1]["path"], 3, "undeclared-use")
	]
	assert findings[0].message.startswith("App uses Store via `@Store Shelf`;")


def test_a_concept_filed_under_dependency_declares_nothing(tmp_path: Path) -> None:
	system_probe_records = _store(tmp_path) + [
		{
			**_file(tmp_path, cultivar="Base", name="Extra Dependency.mdai", text="# Extra Dependency\n"),
			"parent_concept": "Dependency",
			"concept_kind": "subconcept",
		},
		_file(tmp_path, cultivar="Base", name="Reader.mdai", text="# Reader\n\n`@Store Shelf`\n"),
	]
	assert cogrove_gate_py_module._use_findings(system_probe_records) == []


def test_the_grove_dependency_instance_declares_no_cultivar(tmp_path: Path) -> None:
	# Filed in the `@Codex` of Base, it names no `@Cultivar`, and Base keeps
	# the declaration its own `@Dependency` makes.
	system_probe_records = _store(tmp_path) + [
		{
			**_file(
				tmp_path,
				cultivar="Base",
				name="Grove Dependency Instance.mdai",
				text="# Grove Dependency Instance\n\n---\n\n## Dependencies\n",
			),
			"parent_concept": "Grove Dependency",
			"concept_kind": "instance",
		},
		_file(tmp_path, cultivar="Base", name="Reader.mdai", text="# Reader\n\n`@Store Shelf`\n"),
	]
	assert cogrove_gate_py_module._declarations(system_probe_records)["Base"] == {"Store"}
	assert cogrove_gate_py_module._use_findings(system_probe_records) == []


def test_a_programmatic_name_counts(tmp_path: Path) -> None:
	system_probe_records = _store(tmp_path) + [
		_file(
			tmp_path,
			cultivar="Store",
			name="Store Shelf Py Module.py",
			facet="py_module",
			facet_chain=["facet", "executable", "executable_source", "executable_module", "py_module"],
		),
		_file(tmp_path, cultivar="App", name="Reader.mdai", text="# Reader\n\n`pycli` runs store_shelf_py_module.\n"),
	]
	findings = cogrove_gate_py_module._use_findings(system_probe_records)
	assert [(finding.start_line, finding.message.partition(";")[0]) for finding in findings] == [
		(3, "App uses Store via `store_shelf_py_module`")
	]


def test_a_carried_facet_counts(tmp_path: Path) -> None:
	system_probe_records = _store(tmp_path) + [
		_file(tmp_path, cultivar="Store", name="Shelf.mdai", text="# Shelf\n", concept_chain=["facet", "shelf"]),
		_file(tmp_path, cultivar="App", name="Reader Shelf.mdai", text="# Reader Shelf\n", facet="shelf"),
	]
	findings = cogrove_gate_py_module._use_findings(system_probe_records)
	assert [(finding.start_line, finding.message.partition(";")[0]) for finding in findings] == [
		(1, "App uses Store via `@Facet` shelf")
	]


def test_a_digest_file_counts(tmp_path: Path) -> None:
	system_probe_records = _store(tmp_path) + [
		_file(tmp_path, cultivar="App", name="Reader Digest.mdai", text="# Reader Digest\n\n`@Store Shelf`\n", facet="digest"),
	]
	assert len(cogrove_gate_py_module._use_findings(system_probe_records)) == 1


def test_a_scratch_file_is_skipped(tmp_path: Path) -> None:
	system_probe_records = _store(tmp_path) + [
		_file(tmp_path, cultivar="App", name="Reader Scratch.mdai", text="# Reader Scratch\n\n`@Store Shelf`\n", facet="scratch"),
	]
	assert cogrove_gate_py_module._use_findings(system_probe_records) == []


def test_a_probe_cache_output_is_skipped(tmp_path: Path) -> None:
	system_probe_records = _store(tmp_path) + [
		_file(tmp_path, cultivar="App", name="Reader Probe Cache Output.mdai", text="# Reader Probe Cache Output\n\n`@Store Shelf`\n", facet="probe_cache_output"),
	]
	assert cogrove_gate_py_module._use_findings(system_probe_records) == []


def test_a_no_lint_file_is_skipped(tmp_path: Path) -> None:
	card = "# Card\n\n---\n\n<!-- mdai-no-lint -->\n\n---\n\n`@Store Shelf`\n"
	system_probe_records = _store(tmp_path) + [
		_file(tmp_path, cultivar="App", name="Card.mdai", text=card),
	]
	assert cogrove_gate_py_module._use_findings(system_probe_records) == []


def test_a_file_that_silences_concept_references_is_skipped(tmp_path: Path) -> None:
	card = (
		"# Card\n\n---\n\n<!-- mdai-no-lint concept-reference -->\n\n---\n\n"
		"## Body\n\n`@Store Shelf`\n"
	)
	system_probe_records = _store(tmp_path) + [
		_file(tmp_path, cultivar="App", name="Card.mdai", text=card),
	]
	assert cogrove_gate_py_module._use_findings(system_probe_records) == []


def test_naming_the_directive_under_an_mdai_heading_does_not_skip(tmp_path: Path) -> None:
	# `@Mdai File` decides what opts out: only the directive in its own slot.
	text = (
		"# Reader\n\n---\n\n## Notes\n\n"
		"```\n<!-- mdai-no-lint -->\n```\n\n`@Store Shelf`\n"
	)
	system_probe_records = _store(tmp_path) + [
		_file(tmp_path, cultivar="App", name="Reader.mdai", text=text),
	]
	assert len(cogrove_gate_py_module._use_findings(system_probe_records)) == 1


def test_a_placeholder_is_skipped(tmp_path: Path) -> None:
	system_probe_records = _store(tmp_path) + [
		_file(tmp_path, cultivar="App", name="Reader.mdai", text="# Reader\n\n`@<Store Shelf>`\n"),
	]
	assert cogrove_gate_py_module._use_findings(system_probe_records) == []


def test_a_string_in_a_test_file_is_skipped(tmp_path: Path) -> None:
	system_probe_records = _store(tmp_path) + [
		_file(
			tmp_path,
			cultivar="App",
			name="Reader Py Module Test.py",
			text='FIXTURE = "`@Store Shelf`"\n# `@Store Shelf`\n',
			facet="py_module_test",
		),
	]
	findings = cogrove_gate_py_module._use_findings(system_probe_records)
	assert [(finding.start_line, finding.message.partition(";")[0]) for finding in findings] == [
		(2, "App uses Store via `@Store Shelf`")
	]


def test_a_structural_error_is_a_finding_on_its_file() -> None:
	system_probe_records = [
		{"cultivar": "Store", "path": "Store/Shelf.mdai", "structural_error": None},
		{"cultivar": "Store", "path": "Store/Complaints.mdai", "structural_error": "sits in no `@Concept - Folder`"},
	]
	assert cogrove_gate_py_module._structural_findings(system_probe_records) == [
		quality_gate_py_module.Finding(
			path="Store/Complaints.mdai",
			code="structural-error",
			message="sits in no `@Concept - Folder`",
		)
	]


def test_a_forbidden_word_in_an_uncommitted_file_is_a_warning_on_its_line(monkeypatch: pytest.MonkeyPatch) -> None:
	read: list[list[str]] = []
	monkeypatch.setattr(
		version_control_py_module, "uncommitted_paths", lambda: ["Shop/Notes.mdai", "Shop/Prices.py"]
	)

	def check(paths: list[str]) -> list[dict]:
		read.append(paths)
		return [{"path": "Shop/Notes.mdai", "line": 8, "word": "book", "system_term": "Book", "message": "reword it"}]

	monkeypatch.setattr(check_for_forbidden_words_py_module, "check_for_forbidden_words", check)
	assert cogrove_gate_py_module._forbidden_word_findings() == [
		quality_gate_py_module.Finding(
			path="Shop/Notes.mdai",
			start_line=8,
			end_line=8,
			code="forbidden-word",
			severity="warning",
			message="reword it",
		)
	]
	assert read == [["Shop/Notes.mdai", "Shop/Prices.py"]]


def test_each_check_is_fast() -> None:
	assert {check.tier for check in cogrove_gate_py_module.checks()} == {"fast"}

import re
from pathlib import Path
from types import SimpleNamespace

import pytest

import cogrove_gate_py_module
import cogrove_py_module
import command_py_module
import heading_hook_py_module
import py_lib_py_module
import quality_gate_py_module
import version_control_py_module


def _write(path: Path, *, text: str) -> str:
	path.parent.mkdir(parents=True, exist_ok=True)
	path.write_text(text, encoding="utf-8")
	return path.as_posix()


def _cultivar(root: Path, *, cultivar: str, depends: list[str]) -> dict:
	lines = [f"# {cultivar}", "", "---", ""]
	if cultivar == "CoGrove":
		lines.extend(["## Provides a `@Heading Hook`", "", "### Introduces `@CoGrove` Dependencies", ""])
	elif depends:
		lines.extend([
			"## Introduces `@CoGrove` Dependencies", "",
			"`@CoGrove - Provides a Heading Hook - Introduces CoGrove Dependencies`", "",
			"### `@Cultivar`s", "",
		])
		lines += [f"#### `@{name}`\n" for name in [*depends, "CoGrove"]]
	path = _write(root / f"{cultivar}/{cultivar}.mdai", text="\n".join(lines))
	return {
		"cultivar": cultivar,
		"concept": cultivar,
		"path": path,
		"text": "\n".join(lines),
		"facet": "promise_facet",
		"facet_chain": ["promise_facet"],
		"parent_concept": "Cultivar",
		"concept_kind": "instance",
	}


def _file(
	root: Path,
	*,
	cultivar: str,
	name: str,
	text: str = "",
	facet: str = "promise_facet",
	facet_chain: list[str] | None = None,
	concept_chain: list[str] | None = None,
) -> dict:
	# Absolute paths: the gate joins the path of each `@System Probe - Record` onto the `@Grove` `@Folder - Root`.
	path = _write(root / f"{cultivar}/{name}", text=text)
	return {
		"cultivar": cultivar,
		"concept": cultivar,
		"path": path,
		"text": text,
		"facet": facet,
		"facet_chain": facet_chain or [facet],
		"concept_chain": concept_chain or [],
	}


def _store(root: Path) -> list[dict]:
	return [
		_cultivar(root, cultivar="CoGrove", depends=[]),
		_cultivar(root, cultivar="Store", depends=[]),
		_cultivar(root, cultivar="App", depends=["Base"]),
		_cultivar(root, cultivar="Base", depends=["Store"]),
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
	assert findings[0].message == "App uses Store via `@Store Shelf`; declare `@Store` under Introduces CoGrove Dependencies / Cultivars on the `@Promise Facet` of App"


def test_an_application_link_leaves_each_cultivars_uses_with_that_cultivar(tmp_path: Path) -> None:
	records = _store(tmp_path)
	records.append({
		"cultivar": None, "concept": "Recipe Book", "concept_kind": "instance", "parent_concept": "Grove",
		"path": "Recipe Book.mdai", "facet": "promise_facet", "text": "# Recipe Book\n\nFood from `@Store Shelf`.\n",
	})
	reader = _file(tmp_path, cultivar="App", name="Reader.mdai", text="# Reader\n\nFor `@Recipe Book`.\n")
	assert cogrove_gate_py_module._use_findings([*records, reader]) == []
	reader["text"] += "From `@Store Shelf`.\n"
	(finding,) = cogrove_gate_py_module._use_findings([*records, reader])
	assert finding.path == reader["path"] and "App uses Store" in finding.message


def test_only_the_cultivar_promise_facet_declares_its_peers(tmp_path: Path) -> None:
	records = _store(tmp_path)
	text = (
		"---\n\n## Introduces CoGrove Dependencies\n\n"
		"`@CoGrove - Provides a Heading Hook - Introduces CoGrove Dependencies`\n\n### Cultivars\n\n#### `@CoGrove`\n"
	)
	for name, parent, kind, facet in [
		("Other", "Book", "instance", "promise_facet"),
		("Tool", "Cultivar", "subconcept", "promise_facet"),
		("Base Digest", "Cultivar", "instance", "digest"),
	]:
		records.append({
			**_file(tmp_path, cultivar="Base", name=f"{name}.mdai", text=f"# {name}\n\n{text}", facet=facet),
			"parent_concept": parent,
			"concept_kind": kind,
		})
	with heading_hook_py_module.one_scan(system_probe_records=records):
		declared, problems = cogrove_py_module.declared_peers()
	misplaced = "Answer Introduces CoGrove Dependencies on the Cultivar's Promise Facet"
	assert {(Path(path).name, line, why) for path, line, why in problems} == {
		("Other.mdai", 5, misplaced), ("Tool.mdai", 5, misplaced), ("Base Digest.mdai", 5, misplaced),
	}
	assert declared == {"Base": {"Store", "CoGrove"}, "App": {"Base", "CoGrove"}, "CoGrove": set(), "Store": set()}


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


# The shelf asks for a hook the store never offered.
def test_a_section_nobody_collects_is_a_finding_on_its_line(tmp_path: Path) -> None:
	hook = "`@Store - Provides a Heading Hook - Counts Stock`"
	shelf = _file(tmp_path, cultivar="Store", name="Store Shelf.mdai", text=f"# Store Shelf\n\n---\n\n## Counts Stock\n\n{hook}\n")
	store = _cultivar(tmp_path, cultivar="Store", depends=[])
	assert _declaration_findings(records=[_offers(tmp_path), store, shelf]) == [quality_gate_py_module.Finding(
		path=shelf["path"], start_line=5, code="dependency-declaration", message=f"{hook} names no `@Heading Hook`",
	)]


# The store offers to take requests and reads none of them.
def test_an_offer_nobody_answers_for_is_a_finding_on_its_line(tmp_path: Path) -> None:
	store = _cultivar(tmp_path, cultivar="Store", depends=[])
	store["text"] = "# Store\n\n---\n\n## Provides a `@Heading Hook`\n\n### Introduces `@Store` Dependencies\n"
	(finding,) = _declaration_findings(records=[_offers(tmp_path), store])
	assert (finding.path, finding.start_line) == (store["path"], 7)
	assert "until Store answers" in finding.message


# Two pages lose the fences around their ignore lines. Nobody can tell what the ignore files should hold.
def test_a_declaration_nobody_can_read_is_a_finding_on_its_line(test_grove: Path) -> None:
	locations = set()
	for name in ("GroveDb Data", "Ts Language"):
		path = next(test_grove.rglob(name + ".mdai"))
		before, heading, answer = path.read_text().partition("## Introduces `@MachineAI` Dependencies")
		path.write_text(before + heading + answer.replace("```", ""))
		locations.add((path.relative_to(test_grove).as_posix(), before.count("\n") + 1))
	version_control_py_module.commit_paths([path for path, _ in locations], message="Lose two fences")
	findings = _committed_findings()
	assert {(finding.path, finding.start_line) for finding in findings} == locations
	assert all("closed fence" in finding.message for finding in findings)


# One page asks for Caddy in words nobody understands. The gate says so without starting a program.
@pytest.mark.parametrize("body", ["unknown", "On `@Caddyfile`"])
def test_a_command_nobody_can_ask_for_is_a_finding_on_its_line(test_grove: Path, monkeypatch, body: str) -> None:
	path = next(test_grove.rglob("GroveHost Machine Entry Point.mdai"))
	before, heading, answer = path.read_text().partition("## Introduces `@MachineAI` Dependencies")
	path.write_text(before + heading + re.sub(r"(#### caddy\n\n).*", rf"\1{body}", answer))
	rel = path.relative_to(test_grove).as_posix()
	version_control_py_module.commit_paths([rel], message="Break the request for Caddy")
	monkeypatch.setattr(command_py_module, "_machine_path", lambda _: 1 / 0)
	(finding,) = _committed_findings()
	assert (finding.path, finding.start_line) == (rel, before.count("\n") + 1)
	assert "declares caddy" in finding.message and body.removeprefix("On ") in finding.message


# The author commits two ignore files without their rules, and drafts of the right ones do not hide it.
def test_a_committed_file_out_of_step_is_a_finding_with_its_command(test_grove: Path) -> None:
	originals = {name: (test_grove / name).read_bytes() for name in (".gitignore", ".ignore")}
	(test_grove / ".gitignore").write_text("# Missing the exclusions\n")
	(test_grove / ".ignore").unlink()
	version_control_py_module.commit_paths(list(originals), message="Lose the ignore rules")
	for name, data in originals.items():
		(test_grove / name).write_bytes(data)
	findings = _committed_findings()
	assert [finding.path for finding in findings] == [".gitignore", ".ignore"]
	assert all("--resolve files and commit" in finding.message for finding in findings)
	assert {name: (test_grove / name).read_bytes() for name in originals} == originals


# But somebody commits an ignore file without its rules while the gate is reading. This run judges the commit before it.
def test_the_gate_keeps_to_the_commit_it_started_from(test_grove: Path) -> None:
	with quality_gate_py_module.checked_files() as files:
		(test_grove / ".gitignore").write_text("# Missing the exclusions\n")
		version_control_py_module.commit_paths([".gitignore"], message="Lose the ignore rules")
		assert _declaration_findings(records=files.records) == []


def test_a_grove_still_needs_its_promise_facet_when_no_named_files_remain() -> None:
	records = [{"path": "README.md", "structural_error": None}]
	(finding,) = cogrove_gate_py_module._structural_findings(records)
	assert finding.path == f"{py_lib_py_module.primary_grove_folder().name}.mdai"
	assert finding.code == "structural-error"


def test_a_structural_error_is_a_finding_on_its_file() -> None:
	system_probe_records = [
		{"cultivar": None, "path": "Recipe Book.mdai", "structural_error": None},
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


def test_each_check_is_fast() -> None:
	assert {check.tier for check in cogrove_gate_py_module.checks()} == {"fast"}


def _offers(root: Path) -> dict:
	return _file(root, cultivar="Dependency", name="Dependency.mdai", text=(
		"# Dependency\n\n---\n\n## Provides a `@Heading Hook`\n\n### Manages Dependencies\n"
	))


def _declaration_findings(*, records: list[dict]) -> list[quality_gate_py_module.Finding]:
	(check,) = [check for check in cogrove_gate_py_module.checks() if check.name == "Dependency Declarations"]
	return check.run(SimpleNamespace(records=records))


def _committed_findings() -> list[quality_gate_py_module.Finding]:
	with quality_gate_py_module.checked_files() as files:
		return _declaration_findings(records=files.records)

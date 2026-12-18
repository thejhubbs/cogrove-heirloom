from pathlib import Path

import executable_module_wrapper_py_module


def _messages(findings: list[executable_module_wrapper_py_module.WrapperFinding]) -> list[str]:
	return [finding.message for finding in findings]


def _scratch_py_module_wrapper(tmp_path: Path, *, entries: str) -> Path:
	py_module_wrapper = tmp_path / "Scratch Py Module Wrapper.mdai"
	py_module_wrapper.write_text(
		"# Scratch Py Module Wrapper\n\n---\n\n## Import\n\n```python\nimport scratch_py_module\n```\n\n"
		+ entries,
		encoding="utf-8",
	)
	return py_module_wrapper


def test_executable_module_wrapper_matching_its_public_names_has_no_findings(tmp_path: Path) -> None:
	py_module_wrapper = _scratch_py_module_wrapper(
		tmp_path,
		entries="---\n\n## run\n\n### Raises\n\nNothing.\n\n---\n\n## LIMIT\n\n---\n\n## Widget\n",
	)
	assert _messages(executable_module_wrapper_py_module.public_surface_findings(py_module_wrapper, public={"run", "LIMIT", "Widget"})) == []


def test_executable_module_wrapper_reports_missing_unknown_and_repeated_entries(tmp_path: Path) -> None:
	py_module_wrapper = _scratch_py_module_wrapper(
		tmp_path,
		entries="---\n\n## run\n\n---\n\n## Errors\n\n---\n\n## run\n",
	)
	assert _messages(executable_module_wrapper_py_module.public_surface_findings(py_module_wrapper, public={"run", "helper"})) == [
		"`helper` is public but has no entry on the `@Executable Module Wrapper`",
		"entry `Errors` of the `@Executable Module Wrapper` names nothing public",
		"the `@Executable Module Wrapper` has two entries for `run`",
	]


def test_executable_module_wrapper_entry_that_is_more_than_its_name_is_a_finding(tmp_path: Path) -> None:
	py_module_wrapper = _scratch_py_module_wrapper(
		tmp_path, entries="---\n\n## run() -> dict\n\n---\n\n## `LIMIT`\n"
	)
	assert _messages(executable_module_wrapper_py_module.public_surface_findings(py_module_wrapper, public={"run", "LIMIT"})) == [
		"entry `run() -> dict` of the `@Executable Module Wrapper` is not a bare name",
		"entry ``LIMIT`` of the `@Executable Module Wrapper` is not a bare name",
	]


_RUN_ENTRY = (
	"---\n\n## run\n\n### Use\n\n```\nrun(\n\t<path>,\n\tlimit=<limit>\n)\n```\n\n"
	"### Arguments Table\n\n#### path\n\n##### Description\n\nWhere to run.\n\n"
	"##### Positional\n\n##### Required\n\n##### Type\n\nPath\n\n"
	"#### limit\n\n##### Type\n\nint\n\n##### Default\n\n3\n\n"
	"### Returns\n\n#### Type\n\ndict\n"
)

_RUN_SIGNATURE = executable_module_wrapper_py_module.FunctionSignature(
	parameters=(
		executable_module_wrapper_py_module.FunctionParameter(name="path", positional=True, required=True, type="Path"),
		executable_module_wrapper_py_module.FunctionParameter(name="limit", type="int", default="3"),
	),
	returns="dict",
)


def _keyword_arguments(names: list[str]) -> list[str]:
	return [f"{name}=<{name}>" for name in names]


def _signature_findings(py_module_wrapper: Path, *, signatures: dict) -> list[str]:
	return _messages(
		executable_module_wrapper_py_module.signature_findings(
			py_module_wrapper, signatures=signatures, normalize=str.strip, named_arguments=_keyword_arguments
		)
	)


def test_signature_findings_accept_rows_matching_the_code(tmp_path: Path) -> None:
	py_module_wrapper = _scratch_py_module_wrapper(tmp_path, entries=_RUN_ENTRY)
	assert _signature_findings(py_module_wrapper, signatures={("run",): _RUN_SIGNATURE}) == []


def test_signature_findings_report_each_row_that_disagrees_with_the_code(tmp_path: Path) -> None:
	py_module_wrapper = _scratch_py_module_wrapper(tmp_path, entries=_RUN_ENTRY)
	changed = executable_module_wrapper_py_module.FunctionSignature(
		parameters=(
			executable_module_wrapper_py_module.FunctionParameter(name="path", positional=True, type="str"),
			executable_module_wrapper_py_module.FunctionParameter(name="limit", type="int", default="5"),
		),
		returns=None,
	)
	assert _signature_findings(py_module_wrapper, signatures={("run",): changed}) == [
		"`run` argument `path` marks Required; the code disagrees",
		"`run` argument `path` Type is `Path`; the code declares `str`",
		"`run` argument `limit` Default is `3`; the code declares `5`",
		"`run` Returns Type is `dict`; the code declares absent",
	]


def test_signature_findings_report_renamed_or_reordered_parameters(tmp_path: Path) -> None:
	py_module_wrapper = _scratch_py_module_wrapper(tmp_path, entries=_RUN_ENTRY)
	renamed = executable_module_wrapper_py_module.FunctionSignature(
		parameters=(
			executable_module_wrapper_py_module.FunctionParameter(name="limit", type="int", default="3"),
			executable_module_wrapper_py_module.FunctionParameter(name="root", positional=True, required=True, type="Path"),
		),
		returns="dict",
	)
	assert _signature_findings(py_module_wrapper, signatures={("run",): renamed}) == [
		"`run` Arguments Table rows are ['path', 'limit']; the code's parameters are ['limit', 'root']",
		"`run` Use is `run(<path>, limit=<limit>)`; the signature gives `run(<root>, limit=<limit>)`",
	]


def test_signature_findings_hold_each_use_to_its_entry(tmp_path: Path) -> None:
	py_module_wrapper = _scratch_py_module_wrapper(
		tmp_path,
		entries=(
			"---\n\n## Index\n\n"
			"### constructor\n\n#### Use\n\n```\nnew Index()\n```\n\n"
			"### create\n\n#### Use\n\n```\nIndex.create()\n```\n\n"
			"### lookup\n\n#### Use\n\n```\n<index>.lookup(\n\t<stems>...\n)\n```\n\n"
			"#### Arguments Table\n\n##### stems\n\n###### Positional\n\n###### Repeatable\n\n"
			"### size\n\n#### Use\n\n```\n<index>.count()\n```\n\n"
			"### clear\n\nEmpties the index.\n"
		),
	)
	no_arguments = executable_module_wrapper_py_module.FunctionSignature(parameters=(), returns=None)
	constructed = executable_module_wrapper_py_module.FunctionSignature(
		parameters=(), returns=None, hook=True, call="new Index"
	)
	stems = executable_module_wrapper_py_module.FunctionParameter(name="stems", positional=True, repeatable=True)
	signatures = {
		("Index", "constructor"): constructed,
		("Index", "create"): no_arguments,
		("Index", "lookup"): executable_module_wrapper_py_module.FunctionSignature(parameters=(stems,), returns=None),
		("Index", "size"): no_arguments,
		("Index", "clear"): no_arguments,
	}
	assert _signature_findings(py_module_wrapper, signatures=signatures) == [
		"`Index.size` Use calls `<index>.count`",
		"`Index.clear` has no Use block",
	]


def test_signature_findings_write_named_arguments_in_the_language_form(tmp_path: Path) -> None:
	py_module_wrapper = _scratch_py_module_wrapper(tmp_path, entries=_RUN_ENTRY)
	findings = executable_module_wrapper_py_module.signature_findings(
		py_module_wrapper,
		signatures={("run",): _RUN_SIGNATURE},
		normalize=str.strip,
		named_arguments=lambda names: [f"{name}: <{name}>" for name in names],
	)
	assert _messages(findings) == [
		"`run` Use is `run(<path>, limit=<limit>)`; the signature gives `run(<path>, limit: <limit>)`",
	]


def test_signature_findings_require_an_entry_for_each_public_method_but_a_hook(tmp_path: Path) -> None:
	py_module_wrapper = _scratch_py_module_wrapper(
		tmp_path, entries="---\n\n## Index\n\n### size\n\nHow many.\n"
	)
	no_arguments = executable_module_wrapper_py_module.FunctionSignature(parameters=(), returns=None)
	hook = executable_module_wrapper_py_module.FunctionSignature(parameters=(), returns=None, hook=True)
	signatures = {
		("Index", "lookup"): no_arguments,
		("Index", "setup"): hook,
	}
	assert _signature_findings(py_module_wrapper, signatures=signatures) == [
		"`Index.lookup` is public but has no entry on the `@Executable Module Wrapper`",
	]


def test_each_finding_has_the_line_of_the_mdai_heading_it_is_about(tmp_path: Path) -> None:
	py_module_wrapper = _scratch_py_module_wrapper(tmp_path, entries=_RUN_ENTRY + "\n---\n\n## Errors\n")
	lines = py_module_wrapper.read_text(encoding="utf-8").splitlines()
	changed = executable_module_wrapper_py_module.FunctionSignature(
		parameters=(
			executable_module_wrapper_py_module.FunctionParameter(name="path", positional=True, required=True, type="str"),
			executable_module_wrapper_py_module.FunctionParameter(name="limit", type="int", default="3"),
		),
		returns="list",
	)
	found = executable_module_wrapper_py_module.signature_findings(
		py_module_wrapper, signatures={("run",): changed}, normalize=str.strip, named_arguments=_keyword_arguments
	)
	assert [lines[finding.line - 1] for finding in found] == ["#### path", "### Returns"]
	(surface,) = executable_module_wrapper_py_module.public_surface_findings(py_module_wrapper, public={"run"})
	assert lines[surface.line - 1] == "## Errors"
	(missing,) = executable_module_wrapper_py_module.public_surface_findings(py_module_wrapper, public={"run", "Errors", "LIMIT"})
	assert missing.line is None

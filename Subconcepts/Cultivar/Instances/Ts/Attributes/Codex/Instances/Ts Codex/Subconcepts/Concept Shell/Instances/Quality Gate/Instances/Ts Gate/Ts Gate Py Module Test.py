from pathlib import Path

import pytest

import ts_gate_py_module


_ROOT = ts_gate_py_module._GROVE_FOLDER_ROOT


def test_each_node_tool_names_the_install_where_node_modules_lacks_it(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
	monkeypatch.setattr(ts_gate_py_module, "_GROVE_FOLDER_ROOT", tmp_path)
	for findings in (
		ts_gate_py_module._vitest_findings(),
		ts_gate_py_module._tsc_findings(),
		ts_gate_py_module._eslint_findings(),
	):
		(finding,) = findings
		assert (finding.path, finding.code, finding.severity) == ("package.json", "tool-missing", "error")
		assert "pycli install_dependencies_py_script" in finding.message


def test_a_node_tool_that_fails_and_writes_nothing_is_an_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setattr(ts_gate_py_module, "_GROVE_FOLDER_ROOT", tmp_path)
	tool = tmp_path / "node_modules/.bin/eslint"
	tool.parent.mkdir(parents=True)
	tool.write_text("#!/bin/sh\nexit 2\n", encoding="utf-8")
	tool.chmod(0o755)
	(finding,) = ts_gate_py_module._eslint_findings()
	assert (finding.path, finding.code) == ("eslint.config.mjs", "tool-unread")


# What `vitest run --reporter=json --includeTaskLocation` gives for a failing test and a passing one.
def test_a_vitest_failure_sits_on_its_failing_line() -> None:
	file = str(_ROOT / "Shelf/Shelf Ts Module Test.ts")
	report = {
		"testResults": [
			{
				"status": "failed",
				"message": "",
				"name": file,
				"assertionResults": [
					{
						"fullName": "shelf holds two",
						"status": "failed",
						"failureMessages": [f"AssertionError: expected 1 to be 2 // Object.is equality\n    at {file}:6:17\n    at file:///node_modules/vitest/run.js:1695:35"],
						"location": {"line": 4, "column": 2},
					},
					{"fullName": "shelf is fine", "status": "passed", "failureMessages": [], "location": {"line": 8, "column": 2}},
				],
			}
		]
	}
	(finding,) = ts_gate_py_module._vitest_failures(report)
	assert (finding.path, finding.start_line, finding.code) == ("Shelf/Shelf Ts Module Test.ts", 6, "test-failed")
	assert finding.message == "shelf holds two failed: AssertionError: expected 1 to be 2 // Object.is equality"


def test_a_test_file_that_fails_to_run_sits_on_its_file() -> None:
	report = {
		"testResults": [
			{"status": "failed", "message": "Failed to load url shelf", "name": str(_ROOT / "Shelf/Shelf Ts Module Test.ts"), "assertionResults": []}
		]
	}
	(finding,) = ts_gate_py_module._vitest_failures(report)
	assert (finding.path, finding.start_line, finding.message) == ("Shelf/Shelf Ts Module Test.ts", None, "Failed to load url shelf")


# What `tsc --pretty false` prints, with a path that holds a space and a message of more than one line.
def test_each_tsc_diagnostic_keeps_its_place_and_its_whole_message() -> None:
	text = (
		"Shelf/Bad Ts Module.ts(1,14): error TS2322: Type 'string' is not assignable to type 'number'.\n"
		"Shelf/Other Ts Module.ts(3,1): error TS2345: Argument of type 'A' is not assignable.\n"
		"  Property 'b' is missing in type 'A'.\n"
		"error TS5023: Unknown compiler option 'shelf'.\n"
	)
	findings = ts_gate_py_module._tsc_diagnostics(text)
	assert [(finding.path, finding.start_line, finding.code) for finding in findings] == [
		("Shelf/Bad Ts Module.ts", 1, "TS2322"),
		("Shelf/Other Ts Module.ts", 3, "TS2345"),
		("tsconfig.json", None, "TS5023"),
	]
	assert findings[1].message.endswith("\nProperty 'b' is missing in type 'A'.")


# What `eslint -f json` gives for a warning, and for a file it cannot parse.
def test_an_eslint_warning_stays_a_warning_and_a_parse_error_has_a_code() -> None:
	file = str(_ROOT / "Shelf/Lint Ts Module.ts")
	warning = ts_gate_py_module._eslint_finding(
		{"ruleId": "prefer-const", "severity": 1, "message": "'n' is never reassigned.", "line": 1, "column": 5, "endLine": 1, "endColumn": 17},
		file=file,
	)
	assert (warning.path, warning.start_line, warning.severity, warning.code) == ("Shelf/Lint Ts Module.ts", 1, "warning", "prefer-const")
	fatal = ts_gate_py_module._eslint_finding(
		{"ruleId": None, "fatal": True, "severity": 2, "message": "Parsing error: Unexpected token :", "line": 1, "column": 19},
		file=file,
	)
	assert (fatal.severity, fatal.code) == ("error", "parse-error")


def test_an_advisory_sits_on_the_line_of_its_package_in_the_lockfile() -> None:
	lock_text = '{\n  "packages": {\n    "node_modules/picomatch": {\n      "version": "2.3.1"\n    }\n  }\n}\n'
	assert ts_gate_py_module._lock_line(lock_text, name="picomatch") == 3
	assert ts_gate_py_module._lock_line(lock_text, name="vite") is None


def test_each_check_has_its_tier() -> None:
	assert {check.name: check.tier for check in ts_gate_py_module.checks()} == {
		"vitest": "full",
		"typecheck": "fast",
		"eslint": "fast",
		"npm audit": "full",
		"`@Ts Module Wrapper`": "fast",
	}


def _ts_module_findings(text: str, *, ts_module_wrapper: Path) -> list[str]:
	return [
		finding.message
		for finding in ts_gate_py_module._ts_module_findings(
			text, ts_module="Shelf/Scratch Ts Module.ts", ts_module_wrapper=ts_module_wrapper
		)
	]


def _ts_module_wrapper(tmp_path: Path, *, entries: str) -> Path:
	ts_module_wrapper = tmp_path / "Scratch Ts Module Wrapper.mdai"
	ts_module_wrapper.write_text("# Scratch Ts Module Wrapper\n\n---\n\n" + entries, encoding="utf-8")
	return ts_module_wrapper


def _audit_report(advisories: list[dict]) -> dict:
	# npm lists an advisory under its own package, and names that package
	# as the carrier under each package that depends on it.
	vulnerabilities = {"carrier": {"severity": "high", "via": [a["name"] for a in advisories]}}
	for advisory in advisories:
		vulnerabilities[advisory["name"]] = {"severity": advisory["severity"], "via": [advisory]}
	return {"vulnerabilities": vulnerabilities}


_PICOMATCH = {
	"name": "picomatch",
	"severity": "high",
	"title": "ReDoS",
	"url": "https://github.com/advisories/GHSA-fc5q-39xc-vjpf",
}
_MINIMATCH = {
	"name": "minimatch",
	"severity": "moderate",
	"title": "denial of service",
	"url": "https://github.com/advisories/GHSA-g3hv-75wg-m249",
}


def test_a_high_advisory_blocks_and_a_moderate_one_does_not() -> None:
	advisories = ts_gate_py_module._advisories(_audit_report([_PICOMATCH, _MINIMATCH]))
	assert set(advisories) == {"GHSA-fc5q-39xc-vjpf", "GHSA-g3hv-75wg-m249"}
	blocking = ts_gate_py_module._blocking_advisories(advisories, waived=set())
	assert [(advisory_id, via["name"]) for advisory_id, via in blocking] == [("GHSA-fc5q-39xc-vjpf", "picomatch")]


def test_a_waived_advisory_is_passed_over_and_any_other_still_blocks() -> None:
	other = {**_PICOMATCH, "name": "vite", "severity": "critical", "url": "https://github.com/advisories/GHSA-aaaa-bbbb-cccc"}
	advisories = ts_gate_py_module._advisories(_audit_report([_PICOMATCH, other]))
	blocking = ts_gate_py_module._blocking_advisories(advisories, waived={"GHSA-fc5q-39xc-vjpf"})
	assert [(advisory_id, via["name"]) for advisory_id, via in blocking] == [("GHSA-aaaa-bbbb-cccc", "vite")]
	assert ts_gate_py_module._blocking_advisories(
		ts_gate_py_module._advisories(_audit_report([_PICOMATCH])), waived={"GHSA-fc5q-39xc-vjpf"}
	) == []


def test_each_row_of_the_waived_advisory_table_is_an_advisory_id() -> None:
	spec = ts_gate_py_module.MdaiFile.from_text(
		"# Scratch\n\n---\n\n## Waived Advisory Table\n\n### GHSA-fc5q-39xc-vjpf\n\n#### Reason\n\nNo fixed release.\n"
	)
	assert ts_gate_py_module._waived_advisories(spec) == {"GHSA-fc5q-39xc-vjpf"}
	bare = ts_gate_py_module.MdaiFile.from_text("# Scratch\n\n---\n\n## Body\n\nNothing waived.\n")
	assert ts_gate_py_module._waived_advisories(bare) == set()


def _shape(signature) -> tuple:
	return (
		[
			(p.name, p.positional, p.repeatable, p.required, p.type, p.default)
			for p in signature.parameters
		],
		signature.returns,
	)


def test_named_declaration_exports_match_their_ts_module_wrapper(tmp_path: Path) -> None:
	text = (
		"export function liftMdai(text: string): string { return text; }\n"
		"export async function load(): Promise<void> {}\n"
		"export interface MdaiHeadingNode { level: number }\n"
		"export type Hit = MdaiHeadingNode | undefined;\n"
		"export const LIMIT = 3;\n"
		"export class Index {}\n"
		"function internal(): void {}\n"
	)
	ts_module_wrapper = _ts_module_wrapper(
		tmp_path,
		entries="## liftMdai\n\n### Use\n\n```\nliftMdai(\n\t<text>\n)\n```\n\n"
		"### Arguments Table\n\n#### text\n\n##### Positional\n\n##### Required\n\n"
		"##### Type\n\nstring\n\n### Returns\n\n#### Type\n\nstring\n\n---\n\n"
		"## load\n\n### Use\n\n```\nload()\n```\n\n### Returns\n\n#### Type\n\nPromise<void>\n\n---\n\n"
		"## MdaiHeadingNode\n\n---\n\n## Hit\n\n---\n\n## LIMIT\n\n---\n\n## Index\n",
	)
	assert _ts_module_findings(text, ts_module_wrapper=ts_module_wrapper) == []


def test_other_export_forms_and_missing_entries_are_findings(tmp_path: Path) -> None:
	text = (
		"export function shown(): void {}\n"
		"export function hidden(): void {}\n"
		"export { shown as alias };\n"
		"export default shown;\n"
	)
	ts_module_wrapper = _ts_module_wrapper(tmp_path, entries="## shown\n\n### Use\n\n```\nshown()\n```\n")
	assert _ts_module_findings(text, ts_module_wrapper=ts_module_wrapper) == [
		"`export { shown as alias };` is not a named declaration export",
		"`export default shown;` is not a named declaration export",
		"`hidden` is public but has no entry on the `@Executable Module Wrapper`",
	]


def test_signatures_read_a_subject_and_its_options_object() -> None:
	text = (
		"interface RunOptions {\n"
		"\troot: string;\n"
		"\t/** How long to wait. */\n"
		"\ttimeout?: number;\n"
		"}\n"
		"export async function run(\n"
		"\tscript: string,\n"
		"\t{ root, timeout = 5 }: RunOptions,\n"
		"): Promise<{ ok: boolean; text: string }> {\n"
		"\treturn { ok: true, text: `${script}{}` };\n"
		"}\n"
		"export function inline(\n"
		"\t{ flags = [] }: { flags?: string[] } = {},\n"
		"): void {}\n"
		"export function join(...parts: string[]): string { return parts.join(); }\n"
	)
	signatures = ts_gate_py_module._signatures(text)
	assert _shape(signatures[("run",)]) == (
		[
			("script", True, False, True, "string", None),
			("root", False, False, True, "string", None),
			("timeout", False, False, False, "number", "5"),
		],
		"Promise<{ ok: boolean; text: string }>",
	)
	assert _shape(signatures[("inline",)]) == ([("flags", False, False, False, "string[]", "[]")], None)
	assert _shape(signatures[("join",)]) == ([("parts", True, True, False, "string[]", None)], "string")


def test_signatures_read_public_class_members_only() -> None:
	text = (
		"export class Lifecycle<T> {\n"
		"\tprivate dirty = false;\n"
		"\treadonly onReady = this.emitter.event;\n"
		"\tconstructor(private readonly options: Options<T>) {}\n"
		"\trequestBuild(): void {}\n"
		"\tprivate async runBuild(): Promise<void> {}\n"
		"\tget ready(): boolean { return true; }\n"
		"\tlookup(stem: string): T | undefined { return undefined; }\n"
		"}\n"
	)
	signatures = ts_gate_py_module._signatures(text)
	assert sorted(signatures) == [
		("Lifecycle", "constructor"), ("Lifecycle", "lookup"), ("Lifecycle", "requestBuild"),
	]
	assert _shape(signatures[("Lifecycle", "constructor")]) == (
		[("options", True, False, True, "Options<T>", None)],
		None,
	)
	assert _shape(signatures[("Lifecycle", "lookup")]) == (
		[("stem", True, False, True, "string", None)],
		"T | undefined",
	)
	constructor, lookup = signatures[("Lifecycle", "constructor")], signatures[("Lifecycle", "lookup")]
	assert (constructor.hook, constructor.call) == (True, "new Lifecycle")
	assert (lookup.hook, lookup.call) == (False, None)


def test_named_arguments_travel_in_one_options_object() -> None:
	assert ts_gate_py_module._named_arguments([]) == []
	assert ts_gate_py_module._named_arguments(["root", "timeout"]) == [
		"{\n\t\troot: <root>,\n\t\ttimeout: <timeout>\n\t}"
	]


def test_ts_module_wrapper_rows_that_disagree_with_the_code_are_findings(tmp_path: Path) -> None:
	text = "export function greet(name: string, { loud = false }: { loud?: boolean } = {}): string { return name; }\n"
	ts_module_wrapper = _ts_module_wrapper(
		tmp_path,
		entries="## greet\n\n### Use\n\n```\ngreet(\n\t<name>,\n\t{\n\t\tloud: <loud>\n\t}\n)\n```\n\n"
		"### Arguments Table\n\n#### name\n\n##### Positional\n\n##### Required\n\n"
		"##### Type\n\nnumber\n\n#### loud\n\n##### Type\n\nboolean\n\n### Returns\n\n#### Type\n\nstring\n",
	)
	assert _ts_module_findings(text, ts_module_wrapper=ts_module_wrapper) == [
		"`greet` argument `name` Type is `number`; the code declares `string`",
		"`greet` argument `loud` Default is absent; the code declares `false`",
	]


def test_an_export_finding_sits_on_the_module_and_an_entry_finding_on_the_wrapper(tmp_path: Path) -> None:
	text = "export function shown(): void {}\nexport default shown;\n"
	ts_module_wrapper = _ts_module_wrapper(tmp_path, entries="## shown\n\n### Use\n\n```\nshown()\n```\n\n---\n\n## gone\n")
	findings = ts_gate_py_module._ts_module_findings(
		text, ts_module="Shelf/Scratch Ts Module.ts", ts_module_wrapper=ts_module_wrapper
	)
	assert [(finding.path, finding.start_line) for finding in findings] == [
		("Shelf/Scratch Ts Module.ts", 2),
		("Shelf/Scratch Ts Module Wrapper.mdai", 15),
	]

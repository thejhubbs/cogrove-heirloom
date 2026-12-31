import dataclasses
import subprocess
from pathlib import Path

import pytest

import py_bootstrap
import quality_gate_py_module

import ts_gate_py_module
import version_control_py_module


_ROOT = py_bootstrap.GROVE_FOLDER_ROOT


def test_each_node_tool_names_the_install_where_node_modules_lacks_it(test_grove: Path) -> None:
	with quality_gate_py_module.checked_files() as files:
		for findings in (
			ts_gate_py_module._vitest_findings(files),
			ts_gate_py_module._tsc_findings(files),
			ts_gate_py_module._ts_module_wrapper_findings(files),
		):
			(finding,) = findings
			assert (finding.path, finding.code, finding.severity) == ("package.json", "tool-missing", "error")
			assert "pycli install_dependencies_py_script" in finding.message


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
	(finding,) = ts_gate_py_module._vitest_failures(report, root=_ROOT)
	assert (finding.path, finding.start_line, finding.code) == ("Shelf/Shelf Ts Module Test.ts", 6, "test-failed")
	assert finding.message == "shelf holds two failed: AssertionError: expected 1 to be 2 // Object.is equality"


def test_a_test_file_that_fails_to_run_sits_on_its_file() -> None:
	report = {
		"testResults": [
			{"status": "failed", "message": "Failed to load url shelf", "name": str(_ROOT / "Shelf/Shelf Ts Module Test.ts"), "assertionResults": []}
		]
	}
	(finding,) = ts_gate_py_module._vitest_failures(report, root=_ROOT)
	assert (finding.path, finding.start_line, finding.message) == ("Shelf/Shelf Ts Module Test.ts", None, "Failed to load url shelf")


def test_tsc_checks_the_chosen_sources_settings_and_paths(test_grove: Path) -> None:
	(test_grove / "node_modules").symlink_to(_ROOT / "node_modules", target_is_directory=True)
	example = "Subconcepts/Cultivar/Instances/Shelf.ts"
	(test_grove / example).write_text("export function label(word) { return word; }\n")
	config = test_grove / "tsconfig.json"
	config.write_text(config.read_text().replace('"strict": true', '"strict": true, "noImplicitAny": false'))
	editor_map = test_grove / ".cache/tsconfig.paths.json"
	editor_map.parent.mkdir(exist_ok=True)
	editor_map.write_text("broken")
	with quality_gate_py_module.checked_files() as files:
		assert ts_gate_py_module._tsc_findings(files) == []
		assert (files.root / ".cache/tsconfig.paths.json").is_file()
		assert not (files.root / "tsconfig.paths.json").exists()
	version_control_py_module.commit_paths([example], message="Add an untyped parameter")
	(test_grove / example).unlink()
	with quality_gate_py_module.checked_files() as files:
		(finding,) = ts_gate_py_module._tsc_findings(files)
	assert (finding.code, finding.path, finding.start_line) == ("TS7006", example, 1)
	version_control_py_module.commit_paths([config.name], message="Allow parameters without an explicit type")
	with quality_gate_py_module.checked_files() as files:
		assert ts_gate_py_module._tsc_findings(files) == []
	assert editor_map.read_text() == "broken"


# What `tsc --pretty false` prints, with a path that holds a space and a message of more than one line.
def test_each_tsc_diagnostic_keeps_its_place_and_its_whole_message() -> None:
	text = (
		"Shelf/Bad Ts Module.ts(1,14): error TS2322: Type 'string' is not assignable to type 'number'.\n"
		"Shelf/Other Ts Module.ts(3,1): error TS2345: Argument of type 'A' is not assignable.\n"
		"  Property 'b' is missing in type 'A'.\n"
		"error TS5023: Unknown compiler option 'shelf'.\n"
	)
	findings = ts_gate_py_module._tsc_diagnostics(text, root=_ROOT)
	assert [(finding.path, finding.start_line, finding.code) for finding in findings] == [
		("Shelf/Bad Ts Module.ts", 1, "TS2322"),
		("Shelf/Other Ts Module.ts", 3, "TS2345"),
		("tsconfig.json", None, "TS5023"),
	]
	assert findings[1].message.endswith("\nProperty 'b' is missing in type 'A'.")
	assert [finding.marked_by_extension for finding in findings] == [True, True, False]


def test_an_advisory_sits_on_the_line_of_its_package_in_the_lockfile() -> None:
	lock_text = '{\n  "packages": {\n    "node_modules/picomatch": {\n      "version": "2.3.1"\n    }\n  }\n}\n'
	assert ts_gate_py_module._lock_line(lock_text, name="picomatch") == 3
	assert ts_gate_py_module._lock_line(lock_text, name="vite") is None


def test_each_check_has_its_tier_and_uses_of_installed_packages() -> None:
	assert {
		check.name: (check.tier, tuple(held.lockfile for held in check.packages)) for check in ts_gate_py_module.checks()
	} == {
		"vitest": ("full", ("package-lock.json",)),
		"typecheck": ("fast", ("package-lock.json",)),
		"Ts Linter": ("fast", ("package-lock.json",)),
		"npm audit": ("full", ()),
		"`@Ts Module Wrapper`": ("fast", ("package-lock.json",)),
	}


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
	promise_facet = ts_gate_py_module.MdaiFile.from_text(
		"# Scratch\n\n---\n\n## Waived Advisory Table\n\n### GHSA-fc5q-39xc-vjpf\n\n#### Reason\n\nNo fixed release.\n"
	)
	assert ts_gate_py_module._waived_advisories(promise_facet) == {"GHSA-fc5q-39xc-vjpf"}
	bare = ts_gate_py_module.MdaiFile.from_text("# Scratch\n\n---\n\n## Body\n\nNothing waived.\n")
	assert ts_gate_py_module._waived_advisories(bare) == set()


def test_an_audit_waiver_takes_effect_at_commit(test_grove: Path, monkeypatch) -> None:
	# An empty package list makes any waiver stale and runs no external audit.
	monkeypatch.setattr(ts_gate_py_module, "_package_roots", lambda files: [])
	monkeypatch.setattr(ts_gate_py_module.shutil, "which", lambda name: name)
	path = next(test_grove.rglob("Ts Gate.mdai"))
	path.write_text(path.read_text().replace(
		"## Waived Advisory Table\n", "## Waived Advisory Table\n\n### GHSA-fc5q-39xc-vjpf\n\n#### Reason\n\nTest.\n"
	))
	with quality_gate_py_module.checked_files() as files:
		assert ts_gate_py_module._npm_audit_findings(files) == []
	rel = path.relative_to(test_grove).as_posix()
	version_control_py_module.commit_paths([rel], message="Waive the advisory")
	with quality_gate_py_module.checked_files() as files:
		(finding,) = ts_gate_py_module._npm_audit_findings(files)
	assert (finding.code, finding.path) == ("advisory-waiver-stale", rel)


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
	entry = (
		"## liftMdai\n\n### Use\n\n```\nliftMdai(\n\t<text>\n)\n```\n\n"
		"### Arguments Table\n\n#### text\n\n##### Positional\n\n##### Required\n\n"
		"##### Type\n\nstring\n\n### Returns\n\n#### Type\n\nstring\n\n---\n\n"
		"## load\n\n### Use\n\n```\nload()\n```\n\n### Returns\n\n#### Type\n\nPromise<void>\n\n---\n\n"
		"## MdaiHeadingNode\n\n---\n\n## Hit\n\n---\n\n## LIMIT\n\n---\n\n## Index\n"
	)
	assert _wrapper_check(tmp_path, modules={"Scratch": (text, entry)}) == []


def test_other_export_forms_and_missing_entries_are_findings(tmp_path: Path) -> None:
	text = (
		"export function shown(): void {}\n"
		"export function hidden(): void {}\n"
		"export { shown as alias };\n"
		"export default shown;\n"
	)
	entry = "## shown\n\n### Use\n\n```\nshown()\n```\n"
	findings = _wrapper_check(tmp_path, modules={"Scratch": (text, entry)})
	assert [finding.message for finding in findings] == [
		"`export { shown as alias };` is not a named declaration export",
		"`export default shown;` is not a named declaration export",
		"`hidden` is public but has no entry on the `@Executable Module Wrapper`",
	]


def test_signatures_read_a_subject_and_its_options_object(tmp_path: Path) -> None:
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
	signatures = _read_signatures(tmp_path, source=text)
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


def test_signatures_read_public_class_members_only(tmp_path: Path) -> None:
	text = (
		"export class Lifecycle<T> {\n"
		"\tprivate dirty = false;\n"
		"\treadonly onReady = this.emitter.event;\n"
		"\tconstructor(private readonly options: Options<T>) {}\n"
		"\trequestBuild(): void {}\n"
		"\tprivate async runBuild(): Promise<void> {}\n"
		"\tprotected stop(): void {}\n"
		"\t#close(): void {}\n"
		"\tget ready(): boolean { return true; }\n"
		"\tlookup(stem: string): T | undefined { return undefined; }\n"
		"}\n"
	)
	signatures = _read_signatures(tmp_path, source=text)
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
	entry = (
		"## greet\n\n### Use\n\n```\ngreet(\n\t<name>,\n\t{\n\t\tloud: <loud>\n\t}\n)\n```\n\n"
		"### Arguments Table\n\n#### name\n\n##### Positional\n\n##### Required\n\n"
		"##### Type\n\nnumber\n\n#### loud\n\n##### Type\n\nboolean\n\n### Returns\n\n#### Type\n\nstring\n"
	)
	findings = _wrapper_check(tmp_path, modules={"Scratch": (text, entry)})
	assert [finding.message for finding in findings] == [
		"`greet` argument `name` Type is `number`; the code declares `string`",
		"`greet` argument `loud` Default is absent; the code declares `false`",
	]


def test_an_export_finding_sits_on_the_module_and_an_entry_finding_on_the_wrapper(tmp_path: Path) -> None:
	text = "export function shown(): void {}\nexport default shown;\n"
	entry = "## shown\n\n### Use\n\n```\nshown()\n```\n\n---\n\n## gone\n"
	findings = _wrapper_check(tmp_path, modules={"Shelf/Scratch": (text, entry)})
	assert [(finding.path, finding.start_line) for finding in findings] == [
		("Shelf/Scratch Ts Module.ts", 2),
		("Shelf/Scratch Ts Module Wrapper.mdai", 15),
	]


# A label can depend on the count. Its caller sees the default on the singular row.
def test_comparisons_and_generics_in_the_same_signature(tmp_path: Path) -> None:
	modules = {}
	expected = []
	options = "{ readonly singular?: boolean; labels?: Map<string, number>; }"
	for name, expression, declaration, annotation in (
		("Equal", "count === 1", "", options),
		("Less", "count < 2", f"interface Options {options}\n", "Options"),
		("Greater", "count > 2", f"type Options = {options};\n", "Options"),
	):
		source = (
			f"{declaration}export function label(\n"
			"\tcount: number,\n"
			f"\t{{ singular = {expression}, labels }}: {annotation} = {{}},\n"
			"): boolean { return singular; }\n"
		)
		for suffix, documented in (
			("Match", expression), ("Compact", expression.replace(" ", "")), ("Wrong", expression[:-1] + "9"),
		):
			module = name + suffix
			entry = (
				"## label\n\n### Use\n\n```\nlabel(\n\t<count>,\n\t{\n\t\tsingular: <singular>,\n\t\tlabels: <labels>\n\t}\n)\n```\n\n"
				"### Arguments Table\n\n#### count\n\n##### Positional\n\n##### Required\n\n##### Type\n\nnumber\n\n"
				f"#### singular\n\n##### Type\n\nboolean\n\n##### Default\n\n{documented}\n\n"
				"#### labels\n\n##### Type\n\nMap<string,number>\n\n### Returns\n\n#### Type\n\nboolean\n"
			)
			modules[module] = (source, entry)
			if suffix == "Wrong":
				expected.append((f"{module} Ts Module Wrapper.mdai", _row(entry, name="singular")))
	findings = _wrapper_check(tmp_path, modules=modules)
	assert [(finding.path, finding.start_line) for finding in findings] == sorted(expected)
	assert all("`singular` Default" in finding.message for finding in findings)


# A caller receives both spaces in a label, even when a wrapper lost one.
def test_spaces_in_literals_are_part_of_the_default(tmp_path: Path) -> None:
	modules = {}
	for name, value in (("String", '"a  b"'), ("Template", "`a  ${1} b`"), ("Pattern", "/a  b/.source")):
		source = f"export function label(text: string = {value}): void {{}}\n"
		entry = (
			"## label\n\n### Use\n\n```\nlabel(\n\t<text>\n)\n```\n\n"
			"### Arguments Table\n\n#### text\n\n##### Positional\n\n##### Type\n\nstring\n\n"
			f"##### Default\n\n{value}\n"
		)
		modules[name] = (source, entry)
		modules[name + "Wrong"] = (source, entry.replace("a  ", "a "))
	findings = _wrapper_check(tmp_path, modules=modules)
	assert [(finding.path, finding.start_line) for finding in findings] == [
		(f"{name}Wrong Ts Module Wrapper.mdai", _row(entry, name="text")) for name in ("Pattern", "String", "Template")
	]


# A bad declaration cannot hide a later error in the same file.
def test_unreadable_options_and_forbidden_exports_keep_their_lines(tmp_path: Path) -> None:
	source = (
		"/*\nexport const example = 1;\n*/\n"
		"export function broken(\n\t{ count }: ImportedOptions,\n): void {}\n"
		"  export default broken;\n"
		"export function valid(): number { return 1; }\n"
	)
	entry = "## broken\n\n---\n\n## valid\n\n### Use\n\n```\nvalid()\n```\n\n### Returns\n\n#### Type\n\nstring\n"
	findings = _wrapper_check(tmp_path, modules={"Shelf": (source, entry)})
	assert [(finding.path, finding.start_line) for finding in findings] == [
		("Shelf Ts Module.ts", 5),
		("Shelf Ts Module.ts", 7),
		("Shelf Ts Module Wrapper.mdai", _row(entry, name="Returns")),
	]


# A caller can also reach a method through its interface and a function through a constant.
def test_declarations_without_a_function_keyword_still_have_signatures(tmp_path: Path) -> None:
	source = (
		"export interface Printer { print(text: string): void; }\n"
		"export const limit = 1, start = (): void => {};\n"
	)
	entry = "## Printer\n\n---\n\n## limit\n\n---\n\n## start\n"
	findings = _wrapper_check(tmp_path, modules={"Shelf": (source, entry)})
	assert [(finding.start_line, finding.message) for finding in findings] == [
		(_row(entry, name="Printer"), "`Printer.print` is public but has no entry on the `@Executable Module Wrapper`"),
		(_row(entry, name="start"), "`start` has no Use block"),
	]


# A line break, a comment and a trailing separator all leave the tokens of a call intact.
def test_type_and_default_formatting_preserves_the_tokens(tmp_path: Path) -> None:
	source = (
		"export function label(\n"
		"\tparts: readonly string[] = [\n\t\t\"a\", /* second */ \"b\",\n\t],\n"
		"): { text: string; } { return { text: parts.join() }; }\n"
	)
	entry = (
		"## label\n\n### Use\n\n```\nlabel(\n\t<parts>\n)\n```\n\n"
		"### Arguments Table\n\n#### parts\n\n##### Positional\n\n##### Type\n\nreadonly string[]\n\n"
		"##### Default\n\n[\"a\",\"b\"]\n\n### Returns\n\n#### Type\n\n{text:string}\n"
	)
	findings = _wrapper_check(tmp_path, modules={
		"List": (source, entry),
		"Hole": (source.replace('"b",', '"b",,'), entry),
		"Type": (source, entry.replace("readonly string", "readonlystring")),
	})
	assert [(finding.path, finding.start_line) for finding in findings] == [
		(f"{name} Ts Module Wrapper.mdai", _row(entry, name="parts")) for name in ("Hole", "Type")
	]


# An overload cannot silently take the place of another signature with the same name.
def test_an_ambiguous_or_broken_signature_marks_the_source(tmp_path: Path) -> None:
	entry = "## label\n"
	overloaded = (
		"export function label(count: number): string;\n"
		"export function label(word: string): string;\n"
		"export function label(value: string | number): string { return String(value); }\n"
	)
	findings = _wrapper_check(tmp_path, modules={
		"Broken": ("export function label(\n\tcount: ,\n): void {}\n", entry),
		"Overloaded": (overloaded, entry),
	})
	assert [(finding.path, finding.start_line) for finding in findings] == [
		("Broken Ts Module.ts", 2), ("Overloaded Ts Module.ts", 2),
	]


# The reader must account for every file in its batch, even on exit zero.
@pytest.mark.parametrize("output", ["not json", "{}"])
def test_an_unreadable_or_incomplete_report_fails_the_check(tmp_path: Path, monkeypatch, output: str) -> None:
	def unreadable(command, **kwargs):
		return subprocess.CompletedProcess(command, 0, stdout=output)

	monkeypatch.setattr(subprocess, "run", unreadable)
	(finding,) = _wrapper_check(tmp_path, modules={"Shelf": ("export const limit = 1;", "## limit\n")})
	assert (finding.code, finding.severity) == ("tool-unread", "error")


# A saved correction to the label takes effect with the commit that includes it.
def test_signatures_and_wrappers_come_from_the_checked_commit(test_grove: Path) -> None:
	(test_grove / "node_modules").symlink_to(_ROOT / "node_modules", target_is_directory=True)
	source = "Shelf Ts Module.ts"
	wrapper = "Shelf Ts Module Wrapper.mdai"
	(test_grove / source).write_text("export function label(): string { return \"book\"; }\n")
	path = test_grove / wrapper
	path.write_text(_WRAPPER_HEADER + "## label\n\n### Use\n\n```\nlabel()\n```\n\n### Returns\n\n#### Type\n\nnumber\n")

	def check_label():
		with quality_gate_py_module.checked_files() as files:
			pair = {rel: files.shared[rel] for rel in (source, wrapper)}
			return _wrapper_gate().run(dataclasses.replace(files, shared=pair, private={}))

	version_control_py_module.commit_paths([source, wrapper], message="Describe a label")
	path.write_text(path.read_text().replace("number", "string"))
	(finding,) = check_label()
	assert finding.path == wrapper and "Returns Type" in finding.message
	version_control_py_module.commit_paths([wrapper], message="Correct the return type")
	(test_grove / source).write_text("export function label(): number { return 1; }\n")
	assert check_label() == []


_WRAPPER_HEADER = "# Scratch Ts Module Wrapper\n\n---\n\n"


def _row(entry: str, *, name: str) -> int:
	return next(i for i, line in enumerate((_WRAPPER_HEADER + entry).splitlines(), 1) if line.lstrip("# ") == name)


def _wrapper_check(root: Path, *, modules: dict[str, tuple[str, str]]) -> list[quality_gate_py_module.Finding]:
	(root / "node_modules").symlink_to(_ROOT / "node_modules", target_is_directory=True)
	shared = {}
	for name, (source, entry) in modules.items():
		shared[f"{name} Ts Module.ts"] = source.encode()
		shared[f"{name} Ts Module Wrapper.mdai"] = (_WRAPPER_HEADER + entry).encode()
	for rel, data in shared.items():
		(root / rel).parent.mkdir(parents=True, exist_ok=True)
		(root / rel).write_bytes(data)
	files = quality_gate_py_module.CheckedFiles(root=root, commit="test", artifact_commit=None, shared=shared, private={})
	return _wrapper_gate().run(files)


def _wrapper_gate() -> quality_gate_py_module.Check:
	return next(check for check in ts_gate_py_module.checks() if check.name == "`@Ts Module Wrapper`")


def _read_signatures(root: Path, *, source: str) -> dict:
	(root / "node_modules").symlink_to(_ROOT / "node_modules", target_is_directory=True)
	path = "Scratch Ts Module.ts"
	(root / path).write_text(source)
	report = ts_gate_py_module._read_declarations({path: []}, root=root)[path]
	assert not report["issues"]
	return ts_gate_py_module._signatures(report)

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

import py_bootstrap

import artifact_history_py_module
import command_py_module
import concept_py_module
import py_py_module
import py_lib_py_module
import version_control_py_module
import dependency_py_module as dependency
import heading_hook_py_module
import install_dependencies_py_module as installer
import machineai_py_module


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# Two private files name the same service. A shared file declares a tool.


# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------

def test_an_install_in_another_folder_cannot_read_the_choices_here(tmp_path: Path) -> None:
	with pytest.raises(ValueError, match="pycli -C"):
		py_py_module.declared_packages(tmp_path)


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

def test_one_consumer_can_report_several_checks_even_if_another_breaks(monkeypatch):
	env = {"DISPLAY": "editor"}
	request = dependency.Inspection(root=py_bootstrap.GROVE_FOLDER_ROOT, environ=env)

	def reader(inspection):
		assert inspection.environ is env
		inspection.check("editor", run=lambda: ("fail", "too severe"), on_error="warn")
		inspection.check("tools", run=lambda: ("ok", "ready"))

	def broken(inspection):
		inspection.check("service", run=lambda: ("warn", "offline"))
		raise ValueError("unavailable")

	responders = {"Store": broken, "Reader": reader}
	monkeypatch.setattr(heading_hook_py_module, "collect", lambda hook: [{"concept": key} for key in responders])
	monkeypatch.setattr(heading_hook_py_module, "consumer_module", lambda section: SimpleNamespace(
		manage_dependencies=responders[section["concept"]],
	))
	monkeypatch.setattr(dependency, "declaration_problems", lambda: [])
	dependency.manage(request)
	assert [(row["name"], row["status"]) for row in request.checks] == [
		("service", "warn"), ("editor", "warn"), ("tools", "ok"), ("Store requirements", "fail"),
	]
	assert request.checks[-1]["detail"] == "unavailable"


def test_a_new_provider_can_collect_inspect_and_repair_its_own_requirements(test_grove: Path, monkeypatch) -> None:
	# Only the manager, the print shop and the calendar take part in this example.
	files = py_lib_py_module.CommittedFiles().read_all()
	base = py_bootstrap.CULTIVAR_INSTANCES
	hook = "`@Printing - Provides a Heading Hook - Introduces Printing Dependencies`"
	files[f"{base}/Printing/Printing.mdai"] = (
		"# Printing\n\n---\n\n## Manages Dependencies\n\n`@Dependency - Provides a Heading Hook - Manages Dependencies`\n\n"
		"---\n\n## Provides a `@Heading Hook`\n\n### Introduces `@Printing` Dependencies\n\nName each font.\n"
	).encode()
	files[f"{base}/Town Calendar/Town Calendar.mdai"] = (
		f"# Town Calendar\n\n---\n\n## Introduces `@Printing` Dependencies\n\n{hook}\n\n### Fonts\n\n#### Town Sans\n"
	).encode()
	with heading_hook_py_module.one_scan(shared_files=files, include_artifacts=False):
		records = [
			row for row in heading_hook_py_module.records()
			if Path(row["path"]).name in {"Dependency.mdai", "Printing.mdai", "Town Calendar.mdai"}
		]
	monkeypatch.setattr(artifact_history_py_module, "records", lambda *, include_text: records)
	installed = set()

	def printing(request):
		entries = dependency.read_group(
			request.root, hook=hook, kinds=("Fonts",), kind="Fonts",
			read=lambda answer, group: dependency.entries(answer, group=group, names_only=True),
		)
		missing = sorted(dependency.named_paths(entries).keys() - installed)
		if isinstance(request, dependency.Inspection):
			request.check("fonts", run=lambda: ("fail", ", ".join(missing)) if missing else ("ok", "ready"))
			return

		def supply(_):
			installed.update(missing)
			return {"fonts_added": missing}

		request.prepare(lambda: dependency.Repair(apply=supply))

	monkeypatch.setitem(sys.modules, "printing_py_module", SimpleNamespace(manage_dependencies=printing))
	assert dependency.inspect()["checks"] == [{"name": "fonts", "status": "fail", "detail": "Town Sans"}]
	assert not installed
	assert installer.install()["fonts_added"] == ["Town Sans"]
	assert dependency.inspect()["ok"]
	assert installer.install()["fonts_added"] == []
	assert not version_control_py_module.uncommitted_paths(root=test_grove)


def test_checks_cannot_replace_each_other():
	request = dependency.Inspection(root=py_bootstrap.GROVE_FOLDER_ROOT, environ={})
	request.check("tools", run=lambda: ("ok", "ready"))
	with pytest.raises(ValueError, match="duplicate"):
		request.check("tools", run=lambda: ("ok", "also ready"))
	assert len(request.checks) == 1


@pytest.mark.parametrize("unrelated", [
	"### Version Control\n\n#### Ignores\n\nmissing fence",
	"### IDE Extensions\n\n#### invalid",
	"### IDE Extensions\n\nprose instead of an entry",
])
def test_a_named_group_can_be_read_beside_a_broken_one(monkeypatch, unrelated: str) -> None:
	monkeypatch.setattr(heading_hook_py_module, "collect", lambda hook: [{
		"path": "Desk.mdai", "mdai_heading": "Introduces MachineAI Dependencies",
		"answer": f"{unrelated}\n\n### Commands\n\n#### press",
	}])
	assert [item.name for item in machineai_py_module.declared_commands(py_bootstrap.GROVE_FOLDER_ROOT)] == ["press"]


def test_an_unknown_group_cannot_look_like_an_empty_group() -> None:
	with pytest.raises(ValueError, match="Choose one"):
		dependency.read_group(
			py_bootstrap.GROVE_FOLDER_ROOT, hook="Example", kinds=("Tools",), kind="Tool", read=lambda *_: [],
		)


@pytest.mark.parametrize("problem", [
	"### Commnds\n\n#### press",
	"### Commands\n\n#### two words",
	"### Commands\n\n#### press\n\n### Commands\n\n#### mill",
	"#### orphan",
])
def test_a_command_read_cannot_silently_lose_a_possible_command(monkeypatch, problem: str) -> None:
	monkeypatch.setattr(heading_hook_py_module, "collect", lambda hook: [
		{"path": path, "mdai_heading": "Introduces MachineAI Dependencies", "answer": text}
		for path, text in [("One.mdai", "### Commands\n\n#### binder"), ("Two.mdai", problem)]
	])
	with pytest.raises(ValueError, match="Two.mdai"):
		command_py_module.combined(machineai_py_module.declared_commands(py_bootstrap.GROVE_FOLDER_ROOT))


@pytest.mark.parametrize("answer", [
	"", "### Python Packages", "### Python Packages\n\n##### one",
	"### Python Packages\n\n#### two words", "### Python Packages\n\n#### --flag",
	"### Python Packages\n\n#### one\n\n##### two",
	"### Python Packages\n\n#### one\n\n### Python Packages\n\n#### two",
])
def test_a_malformed_section_names_its_file(monkeypatch, answer: str) -> None:
	_answers(monkeypatch, answers=[("Notes.mdai", answer)])
	with pytest.raises(dependency.DeclarationError, match="Notes.mdai"):
		py_py_module.declared_packages(py_bootstrap.GROVE_FOLDER_ROOT)


# A broken list from the desk must leave the shelves free to report.
def test_a_bad_requirement_in_each_file_reaches_the_reader(monkeypatch) -> None:
	_answers(monkeypatch, answers=[
		("Desk.mdai", "### Python Packages"),
		("Ledger.mdai", "### Python Packages\n\n#### calendar"),
		("Shelves.mdai", "### Unrecognized"),
	])
	with pytest.raises(ValueError) as raised:
		py_py_module.declared_packages(py_bootstrap.GROVE_FOLDER_ROOT)
	message = str(raised.value)
	assert "Desk.mdai needs one H4" in message
	assert "Shelves.mdai has an unexpected" in message
	assert "Ledger.mdai" not in message
	assert len(message.splitlines()) == 1


def test_git_is_needed_even_before_a_venv(monkeypatch) -> None:
	def unavailable(hook):
		raise RuntimeError("cannot list files")

	monkeypatch.setattr(heading_hook_py_module, "collect", unavailable)
	with pytest.raises(dependency.DependencyError, match="cannot list files") as raised:
		installer.install()
	assert "Manages Dependencies" in str(raised.value)


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

def _answers(monkeypatch, *, answers: list[tuple[str, str]]) -> None:
	def give(hook):
		return [
			{"concept": "Notes", "path": path, "mdai_heading": "Introduces Py Dependencies", "answer": text}
			for path, text in answers if "Introduces Py Dependencies" in hook
		]

	monkeypatch.setattr(heading_hook_py_module, "collect", give)


def test_a_provider_cannot_disappear_while_its_consumers_still_ask() -> None:
	source = py_lib_py_module.CommittedFiles()
	files = source.read_all()
	path = source.named("Ts.mdai").relative_to(source.root).as_posix()
	files[path] = files[path].replace(b"`@Dependency - Provides a Heading Hook - Manages Dependencies`", b"Unplugged")
	with heading_hook_py_module.one_scan(shared_files=files, include_artifacts=False):
		problems = dependency.declaration_problems()
	assert any(rel == path and "Start Manages" in problem for rel, _, problem in problems)
	assert any(rel.endswith("Ts Language.mdai") and "does not answer" in problem for rel, _, problem in problems)


def test_only_live_sections_require_migration() -> None:
	source = py_lib_py_module.CommittedFiles()
	files = source.read_all()
	path = source.named("Ts Language.mdai").relative_to(source.root).as_posix()
	old = b"## Depends On\n\n`@Dependency - Provides a Heading Hook - Depends On`\n\n### Commands\n\n#### old\n"
	files[path] += b"\n---\n\n## Notes\n\n```mdai\n" + old + b"```\n"
	with heading_hook_py_module.one_scan(shared_files=files, include_artifacts=False):
		assert not dependency.declaration_problems()
	files[path] += b"\n---\n\n" + old
	files[path] = files[path].replace(b"`@Ts - Provides a Heading Hook - Introduces Ts Dependencies`", b"")
	with heading_hook_py_module.one_scan(shared_files=files, include_artifacts=False):
		problems = dependency.declaration_problems()
	assert len(problems) == 2 and all(rel == path for rel, _, _ in problems)
	assert "Start Introduces Ts" in problems[0][2] and "Move Depends On" in problems[1][2]


def _statuses(report: dict) -> dict[str, str]:
	return {item["name"]: item["status"] for item in report["checks"]}


def test_report_guards_every_check(test_grove: Path, monkeypatch) -> None:
	def boom(root):
		raise RuntimeError("broken virtual environment")

	monkeypatch.setattr(py_py_module, "_check_venv", boom)
	report = dependency.inspect(environ={})
	statuses = _statuses(report)
	assert report["ok"] is False
	assert statuses["venv"] == "fail"
	assert "broken virtual environment" in next(
		item["detail"] for item in report["checks"] if item["name"] == "venv"
	)
	assert statuses["git"] != "fail"
	json.dumps(report)


def test_no_missing_hook_can_give_an_all_clear(monkeypatch) -> None:
	monkeypatch.setattr(heading_hook_py_module, "collect", lambda hook: [])
	report = dependency.inspect()
	assert not report["ok"]
	assert any("Manages Dependencies" in item["detail"] for item in report["checks"])


def test_failure_to_collect_is_a_finding(monkeypatch) -> None:
	def unavailable(hook):
		raise RuntimeError("git ls-files failed")

	monkeypatch.setattr(heading_hook_py_module, "collect", unavailable)
	report = dependency.inspect()
	assert not report["ok"]
	assert _statuses(report)["dependency requirements"] == "fail"
	assert "git ls-files failed" in report["checks"][-1]["detail"]


def test_a_failed_check_does_not_hide_the_next_provider(monkeypatch) -> None:
	def broken(request):
		request.check("launcher", run=lambda: ("fail", "missing"))

	def editor(request):
		request.check("editor", run=lambda: ("ok", "ready"))

	monkeypatch.setattr(dependency, "declaration_problems", lambda: [])
	monkeypatch.setattr(heading_hook_py_module, "collect", lambda hook: [
		{"concept": "Broken"}, {"concept": "Service"}, {"concept": "Editor"},
	])
	monkeypatch.setitem(sys.modules, "service_py_module", None)
	monkeypatch.setitem(sys.modules, "broken_py_module", SimpleNamespace(manage_dependencies=broken))
	monkeypatch.setitem(sys.modules, "editor_py_module", SimpleNamespace(manage_dependencies=editor))
	report = dependency.inspect()
	assert not report["ok"]
	assert _statuses(report) == {"launcher": "fail", "editor": "ok", "Service requirements": "fail"}


def test_the_first_read_stops_before_an_older_launcher_can_open_a_draft(test_grove: Path) -> None:
	launcher = test_grove / "pycli_launcher.py"
	launcher.write_text('exec(open("py_entry.py").read())\n', encoding="utf-8")
	version_control_py_module.commit_paths([launcher.name], message="Use an earlier launcher")
	(test_grove / "py_entry.py").write_text('print("ran the draft")\n', encoding="utf-8")
	result = subprocess.run(
		["bash", "-c", py_py_module.before_install("install_dependencies_py_script --check")],
		cwd=test_grove, capture_output=True, text=True, timeout=30,
	)
	assert result.returncode == 1 and not result.stdout
	assert "incompatible launcher" in result.stderr and str(test_grove) in result.stderr


def _only_python_and_git(tmp_path: Path) -> Path:
	machine = tmp_path / "bin"
	machine.mkdir()
	(machine / "git").symlink_to(shutil.which("git"))
	(machine / "python").symlink_to(sys.executable)
	return machine


def test_the_report_keeps_the_command_and_package_failures_separate(test_grove: Path, tmp_path: Path, monkeypatch) -> None:
	machine = _only_python_and_git(tmp_path)
	monkeypatch.setenv("PATH", str(machine))
	path = next(test_grove.rglob("Ts Language.mdai"))
	path.write_text(path.read_text().replace("#### typescript\n", "#### type script\n"))
	version_control_py_module.commit_paths([path.relative_to(test_grove).as_posix()], message="Break the TypeScript name")
	report = dependency.inspect(environ={})
	details = {item["name"]: item["detail"] for item in report["checks"]}
	statuses = _statuses(report)
	assert statuses["commands"] == statuses["node modules"] == "fail"
	for name in ("caddy", "node", "npm"):
		assert f"{name} not found on PATH" in details["commands"]
	assert "type script" not in details["commands"]
	assert "Ts Language.mdai" in details["node modules"] and "type script" in details["node modules"]
	assert statuses["connectors"] == statuses["ignore files"] == "ok"
	assert statuses["ide extensions"] == "warn"
	assert not (test_grove / ".venv").exists()
	assert not version_control_py_module.uncommitted_paths()


def test_a_broken_exclusion_and_a_missing_command_each_reach_the_report(test_grove: Path, tmp_path: Path, monkeypatch) -> None:
	machine = _only_python_and_git(tmp_path)
	monkeypatch.setenv("PATH", str(machine))
	path = next(test_grove.rglob("GroveDb Data.mdai"))
	path.write_text(path.read_text().replace("```\n*.db\n*.db.tmp\n```", "*.db\n*.db.tmp"))
	version_control_py_module.commit_paths([path.relative_to(test_grove).as_posix()], message="Lose the fence")
	report = dependency.inspect(environ={})
	details = {item["name"]: item["detail"] for item in report["checks"]}
	assert _statuses(report)["ignore files"] == "fail"
	assert "GroveDb Data.mdai needs a closed fence" in details["ignore files"]
	assert [name for name, detail in details.items() if "closed fence" in detail] == ["ignore files"]
	assert "caddy not found on PATH" in details["commands"]
	assert "npm is not on PATH" in details["node modules"]
	assert ".venv" in details["venv"]
	assert not (test_grove / ".venv").exists()
	assert not version_control_py_module.uncommitted_paths()


def test_all_checks_run_before_installation(test_grove: Path, tmp_path: Path) -> None:
	# With just Python and git on PATH, no editor, harness or remote service can be contacted.
	machine = _only_python_and_git(tmp_path)
	assert not (test_grove / ".venv").exists()
	for name in ("py_entry.py", "py_bootstrap.py", "pycli_launcher.py"):
		(test_grove / name).write_text('raise AssertionError("ran the draft")', encoding="utf-8")
	env = {**os.environ, "PATH": str(machine), "PYTHONPATH": ""}
	result = subprocess.run(
		[shutil.which("bash"), "-c", py_py_module.before_install("install_dependencies_py_script --check")],
		env=env, cwd=test_grove, capture_output=True, text=True, check=True,
	)
	report = json.loads(result.stdout)
	statuses = _statuses(report)
	assert report["ok"] is False
	assert statuses["venv"] == statuses["launcher"] == "fail"
	assert "harness" not in statuses and "user profile" not in statuses
	assert statuses["forge sign-in"] == "ok"
	assert statuses["connectors"] == "ok"
	assert statuses["commands"] == "fail"
	assert statuses["ide extensions"] == "warn"
	assert statuses["ignore files"] == "ok"
	assert statuses["cultivars"] == "ok"
	details = {item["name"]: item["detail"] for item in report["checks"]}
	assert py_py_module._pip_install() in details["launcher"]
	install = py_py_module.before_install("install_dependencies_py_script")
	assert install in details["venv"]
	assert "npm is not on PATH" in details["node modules"]
	help_text = subprocess.run(
		[shutil.which("bash"), "-c", install + " --help"],
		env=env, cwd=test_grove, capture_output=True, text=True, check=True,
	).stdout
	assert "install_dependencies_py_script" in help_text
	assert not (test_grove / ".venv").exists()
	assert "Could not check installed extensions" in details["ide extensions"]
	assert "nothing declared" in details["connectors"]
	assert "claude" not in details["commands"] and "codex" not in details["commands"]
	assert set(statuses) == {
		"git", "git identity", "forge sign-in", "cultivars", "connectors", "commands", "ide extensions",
		"ignore files", "launcher", "python venv", "venv", "node modules",
	}
	assert all(set(check) == {"name", "status", "detail"} for check in report["checks"])


def test_an_unusable_interpreter_cannot_prevent_inspection(test_grove: Path, tmp_path: Path) -> None:
	machine = _only_python_and_git(tmp_path)
	broken = test_grove / ".venv/bin/python"
	broken.parent.mkdir(parents=True)
	broken.write_text("#!/bin/sh\nexit 42\n")
	broken.chmod(0o755)
	result = subprocess.run(
		[shutil.which("bash"), "-c", py_py_module.before_install("install_dependencies_py_script --check")],
		env={**os.environ, "PATH": str(machine), "PYTHONPATH": ""}, cwd=test_grove, capture_output=True, text=True, check=True,
	)
	report = json.loads(result.stdout)
	assert not report["ok"] and report["root"] == str(test_grove)
	assert _statuses(report)["venv"] == "fail" and _statuses(report)["cultivars"] == "ok"
	assert any("Python will not start" in check["detail"] for check in report["checks"])
	assert broken.read_text() == "#!/bin/sh\nexit 42\n"
	assert not version_control_py_module.uncommitted_paths(root=test_grove)


def test_one_bad_npm_minimum_still_leaves_caddy_visible(test_grove: Path, tmp_path: Path) -> None:
	machine = _only_python_and_git(tmp_path)
	npm = machine / "npm"
	npm.write_text("#!/bin/sh\necho 9.5\n")
	npm.chmod(0o755)
	application = concept_py_module.grove_promise_facet()
	application.write_text(
		application.read_text().rstrip() + "\n\n---\n\n## Introduces `@MachineAI` Dependencies\n\n"
		"`@MachineAI - Provides a Heading Hook - Introduces MachineAI Dependencies`\n\n"
		"### `@Command`s\n\n#### npm\n\n>=9\n"
	)
	language = next(test_grove.rglob("Ts Language.mdai"))
	original = language.read_text()
	language.write_text(original.replace("#### npm\n\n>=10", "#### npm\n\nwrong"))
	paths = [file.relative_to(test_grove).as_posix() for file in (language, application)]
	version_control_py_module.commit_paths(paths, message="Ask twice for npm and leave one minimum unreadable")

	def inspect():
		result = subprocess.run(
			[shutil.which("bash"), "-c", py_py_module.before_install("install_dependencies_py_script --check")],
			env={**os.environ, "PATH": str(machine), "PYTHONPATH": ""}, cwd=test_grove, capture_output=True, text=True, check=True,
		)
		report = json.loads(result.stdout)
		assert not report["ok"] and _statuses(report)["commands"] == "fail"
		return {item["name"]: item["detail"] for item in report["checks"]}

	details = inspect()
	assert "Ts Language.mdai declares npm with 'wrong'" in details["commands"]
	assert "caddy not found on PATH" in details["commands"]
	assert "npm 9.5" not in details["commands"]
	assert "wrong" in details["node modules"] and "wrong" not in details["venv"]
	language.write_text(original)
	version_control_py_module.commit_paths(paths[:1], message="Restore the higher npm minimum")
	commands = inspect()["commands"]
	assert "npm 9.5, 10 or newer is needed" in commands
	assert all(path in commands for path in paths)
	assert "caddy not found on PATH" in commands
	assert not (test_grove / ".venv").exists()
	assert not version_control_py_module.uncommitted_paths()


def test_a_failed_repair_still_returns_the_checks_after_an_update(test_grove: Path, tmp_path: Path) -> None:
	machine = _only_python_and_git(tmp_path)
	broken = test_grove / ".venv/bin/python"
	broken.parent.mkdir(parents=True)
	broken.write_text("#!/bin/sh\nexit 42\n")
	broken.chmod(0o755)
	result = subprocess.run(
		[shutil.which("bash"), "-c", py_py_module.before_install("install_what_arrived_py_script")],
		env={**os.environ, "PATH": str(machine), "PYTHONPATH": ""}, cwd=test_grove, capture_output=True, text=True, check=True,
	)
	report = json.loads(result.stdout)
	assert not report["ok"] and not report["check"]["ok"]
	assert report["steps"][0]["step"] == "operating system"
	assert [step["state"] for step in report["steps"][-3:]] == ["failed", "held", "done"]
	assert "npm" in report["steps"][-3]["reason"]
	assert _statuses(report["check"])["venv"] == "fail"
	assert _statuses(report["check"])["cultivars"] == "ok"
	assert report["findings"] == [item for item in report["check"]["checks"] if item["status"] != "ok"]
	assert broken.read_text() == "#!/bin/sh\nexit 42\n"
	assert not version_control_py_module.uncommitted_paths()

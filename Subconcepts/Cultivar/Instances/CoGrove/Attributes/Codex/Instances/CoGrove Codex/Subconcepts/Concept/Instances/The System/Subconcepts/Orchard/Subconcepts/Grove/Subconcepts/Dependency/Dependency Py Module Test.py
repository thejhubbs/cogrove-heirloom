from pathlib import Path
from types import SimpleNamespace

import pytest

import py_bootstrap

import command_py_module
import py_py_module
import py_lib_py_module
import dependency_py_module as dependency
import heading_hook_py_module
import install_dependencies_py_module as installer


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
	assert [item.name for item in command_py_module.declared_commands(py_bootstrap.GROVE_FOLDER_ROOT)] == ["press"]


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
		command_py_module.declared_commands(py_bootstrap.GROVE_FOLDER_ROOT)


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
	with pytest.raises(installer.InstallDependenciesError, match="cannot list files") as raised:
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

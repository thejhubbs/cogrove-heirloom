from pathlib import Path
from types import SimpleNamespace

import pytest

import py_bootstrap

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
		dependency.requirements(tmp_path)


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
	dependency.inspect_providers(request)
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


def test_each_name_keeps_its_first_spelling_and_all_declaring_paths(monkeypatch) -> None:
	_answers(monkeypatch, answers=[
		("Alpha.mdai", "### connectors\n\n#### gmail"),
		("Beta.mdai", "### Connectors\n\n#### Gmail\n\n#### Google Docs"),
		("Notes.mdai", "### Connectors\n\n#### GMAIL\n\n#### Calendar"),
	])
	root = py_bootstrap.GROVE_FOLDER_ROOT
	assert dependency.declared_names(root, section="Connectors") == {
		"Calendar": ["Notes.mdai"],
		"gmail": ["Alpha.mdai", "Beta.mdai", "Notes.mdai"],
		"Google Docs": ["Beta.mdai"],
	}
	assert dependency.declared_names(root, section="IDE Extensions") == {}


@pytest.mark.parametrize("unrelated", [
	"### Npm Packages\n\n#### type script",
	"### Npm Packages\n\n#### ink\n\n#### ink",
	"### Python Packages\n\n#### --flag",
	"### Python Packages\n\nprose instead of a package",
	"### Npm Packages\n\n#### ink\n\n### Npm Packages\n\n#### paper",
])
def test_a_named_kind_can_be_read_beside_an_invalid_package_group(monkeypatch, unrelated: str) -> None:
	_answers(monkeypatch, answers=[("Desk.mdai", (
		f"{unrelated}\n\n### `@Command`s\n\n#### press\n\n>=2\n\n"
		"### Connectors\n\n#### Calendar\n\n### IDE Extensions\n\n#### pub.tool"
	))])
	root = py_bootstrap.GROVE_FOLDER_ROOT
	assert dependency.declared_names(root, section="Commands") == {"press": ["Desk.mdai"]}
	assert dependency.declared_names(root, section="IDE Extensions") == {"pub.tool": ["Desk.mdai"]}
	assert dependency.declared_names(root, section="Connectors") == {"Calendar": ["Desk.mdai"]}
	with pytest.raises(dependency.DeclarationError, match="Desk.mdai"):
		dependency.requirements(root)


@pytest.mark.parametrize("kinds", [(), ("Commnds",), ("Commands", "Missing")])
def test_an_unknown_request_cannot_look_like_an_empty_group(kinds: tuple[str, ...]) -> None:
	answer = {"path": "Notes.mdai", "mdai_heading": "Depends On", "answer": "### Commands\n\n#### press"}
	with pytest.raises(ValueError, match="Choose one or more kinds"):
		dependency.requirements_in(answer, kinds=kinds)


@pytest.mark.parametrize("problem", [
	"### Commnds\n\n#### press",
	"### Commands\n\n#### two words",
	"### Commands\n\n#### press\n\n### Commands\n\n#### mill",
	"#### orphan",
])
def test_a_command_read_cannot_silently_lose_a_possible_command(monkeypatch, problem: str) -> None:
	_answers(monkeypatch, answers=[
		("One.mdai", "### Commands\n\n#### binder"),
		("Two.mdai", problem),
	])
	with pytest.raises(dependency.DeclarationError, match="Two.mdai"):
		dependency.declared_names(py_bootstrap.GROVE_FOLDER_ROOT, section="Commands")


@pytest.mark.parametrize("answer", [
	"", "### Commnds\n\n#### one", "### Commands", "### Commands\n\n##### one",
	"### Commands\n\n#### two words", "### Connectors\n\n#### Gmail\n\n#### gmail", "### Python Packages\n\n#### --flag",
	"### Connectors\n\n#### Gmail\n\nan account", "### Commands\n\n#### one\n\n##### two",
	"### Commands\n\n#### one\n\n### Commands\n\n#### two",
])
def test_a_malformed_section_names_its_file(monkeypatch, answer: str) -> None:
	_answers(monkeypatch, answers=[("Notes.mdai", answer)])
	with pytest.raises(installer.InstallDependenciesError, match="Notes.mdai"):
		installer.collect_declarations(py_bootstrap.GROVE_FOLDER_ROOT)


# A broken list from the desk must leave the shelves free to report.
def test_a_bad_requirement_in_each_file_reaches_the_reader(monkeypatch) -> None:
	_answers(monkeypatch, answers=[
		("Desk.mdai", "### Commands"),
		("Ledger.mdai", "### Connectors\n\n#### Calendar"),
		("Shelves.mdai", "### Unrecognized"),
	])
	with pytest.raises(ValueError) as raised:
		dependency.requirements(py_bootstrap.GROVE_FOLDER_ROOT)
	message = str(raised.value)
	assert "Desk.mdai needs one H4" in message
	assert "Shelves.mdai has an unexpected" in message
	assert "Ledger.mdai" not in message
	assert len(message.splitlines()) == 1


def test_git_is_needed_even_before_a_venv(monkeypatch) -> None:
	def unavailable(hook):
		raise RuntimeError("cannot list files")

	monkeypatch.setattr(heading_hook_py_module, "collect", unavailable)
	with pytest.raises(installer.InstallDependenciesError, match="git ls-files") as raised:
		installer.install()
	assert "Depends On" in str(raised.value)
	assert "Keeps Files Out of Version Control" in str(raised.value)


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

def _answers(monkeypatch, *, answers: list[tuple[str, str]]) -> None:
	def give(hook):
		return [
			{"concept": "Notes", "path": path, "mdai_heading": "Depends On", "answer": text}
			for path, text in answers if "Depends On" in hook
		]

	monkeypatch.setattr(heading_hook_py_module, "collect", give)

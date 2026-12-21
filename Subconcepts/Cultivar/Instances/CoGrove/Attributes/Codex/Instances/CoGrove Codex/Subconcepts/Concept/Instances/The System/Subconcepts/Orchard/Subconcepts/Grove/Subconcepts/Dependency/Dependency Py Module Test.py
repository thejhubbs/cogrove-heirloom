from pathlib import Path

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
		installer.collect_declarations(py_bootstrap.GROVE_FOLDER_ROOT)
	assert "Depends On" in str(raised.value)
	assert "Keeps Files Out of Version Control" in str(raised.value)


def test_private_ignore_patterns_never_reach_shared_files(monkeypatch) -> None:
	def answers(hook):
		if "Depends On" in hook:
			return []
		return [{"concept": "Secret", "path": "Subconcepts/Cultivar/Instances/Book/Artifacts/Secret/Secret.mdai",
			"mdai_heading": "Keeps Files Out of Version Control", "answer": "```\n*.secret\n```"}]

	monkeypatch.setattr(heading_hook_py_module, "collect", answers)
	with pytest.raises(installer.InstallDependenciesError, match="private"):
		installer.collect_declarations(py_bootstrap.GROVE_FOLDER_ROOT)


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

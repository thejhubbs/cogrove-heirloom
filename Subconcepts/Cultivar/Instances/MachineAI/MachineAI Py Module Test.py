from pathlib import Path

import pytest

import py_bootstrap

import dependency_py_module
import heading_hook_py_module
import ide_extension_management_py_module as extensions
import ide_py_module
import machineai_py_module
from version_control_py_module import IgnoreGroup


pytestmark = pytest.mark.usefixtures("dependency_sections")


def test_ide_extensions_are_read_once_without_case_with_each_file_that_declares_them(tmp_path: Path) -> None:
	_declare(tmp_path, concept="Beta", text="### IDE Extensions\n\n#### Pub.Tool\n\n#### pub.lint")
	_declare(tmp_path, concept="Alpha", text="### IDE Extensions\n\n#### pub.tool")
	_declare(tmp_path, concept="Grove", text="### IDE Extensions\n\n#### other.speller")

	assert machineai_py_module.declared_extensions(tmp_path) == {
		"other.speller": ["Grove.mdai"],
		"pub.lint": ["Beta.mdai"],
		"pub.tool": ["Alpha.mdai", "Beta.mdai"],
	}


def test_an_invalid_extension_names_who_declared_it(tmp_path: Path) -> None:
	_declare(tmp_path, concept="Alpha", text="### IDE Extensions\n\n#### --bad.id")
	with pytest.raises(ValueError, match="Alpha.mdai.*--bad.id"):
		machineai_py_module.declared_extensions(tmp_path)


def test_this_grove_recommends_the_extension_of_each_gate_and_its_own() -> None:
	names = set(machineai_py_module.declared_extensions(py_bootstrap.GROVE_FOLDER_ROOT))
	assert {"charliermarsh.ruff", "dbaeumer.vscode-eslint", "local.cogrove-ide"} <= names


# The reader keeps private notes out of the history and still wants to search them.
def test_each_file_gives_its_own_ignore_lines(tmp_path: Path) -> None:
	_declare(tmp_path, concept="Reader", text=(
		"### Version Control\n\n#### Ignores\n\n```\n/notes/\n.env\n```\n\n#### Keep Searchable\n\n```\n/notes/\n```"
	))
	_declare(tmp_path, concept="Press", text="### Commands\n\n#### press")
	_declare(tmp_path, concept="Desk", text="### Version Control\n\n#### Ignores\n\n```\n*.draft\n```")

	assert machineai_py_module.declared_ignores(tmp_path) == [
		IgnoreGroup(concept="Desk", lines=("*.draft",)),
		IgnoreGroup(concept="Reader", lines=("/notes/", ".env"), searchable=("/notes/",)),
	]


def test_only_the_fenced_lines_are_ignore_lines(tmp_path: Path) -> None:
	_declare(tmp_path, concept="Alpha", text=(
		"### Version Control\n\n#### Ignores\n\nKeep these out.\n\n```\nkeep-me\n```\n\nnot a pattern"
	))
	assert machineai_py_module.declared_ignores(tmp_path) == [IgnoreGroup(concept="Alpha", lines=("keep-me",))]


@pytest.mark.parametrize(("text", "problem"), [
	("#### Ignores\n\n```\n*.draft", "needs a closed fence"),
	("#### Ignores\n\n*.draft", "needs a closed fence"),
	("#### Keep Searchable\n\n```\n*.draft\n```", "needs Ignores"),
	("#### Ignores\n\n```\n*.draft\n```\n\n#### Excludes\n\n```\n*.tmp\n```", "allows only Ignores"),
])
def test_an_entry_that_could_lose_an_ignore_line_names_its_file(tmp_path: Path, text: str, problem: str) -> None:
	_declare(tmp_path, concept="Drafts", text=f"### Version Control\n\n{text}")
	with pytest.raises(ValueError, match="Drafts.mdai " + problem):
		machineai_py_module.declared_ignores(tmp_path)


def test_private_ignore_patterns_never_reach_shared_files(monkeypatch) -> None:
	def answers(hook):
		return [{"concept": "Secret", "path": "Subconcepts/Cultivar/Instances/Book/Artifacts/Secret/Secret.mdai",
			"mdai_heading": "Introduces MachineAI Dependencies", "answer": "### Version Control\n\n#### Ignores\n\n```\n*.secret\n```"}]

	monkeypatch.setattr(heading_hook_py_module, "collect", answers)
	with pytest.raises(ValueError, match="private"):
		machineai_py_module.declared_ignores(py_bootstrap.GROVE_FOLDER_ROOT)


# A recommended extension can be missing even when all the local files agree.
def test_the_editor_has_to_confirm_the_recommendation(tmp_path: Path, monkeypatch) -> None:
	_declare(tmp_path, concept="Proofreader", text=(
		"### IDE Extensions\n\n#### pub.tool\n\n### Version Control\n\n#### Ignores\n\nmissing fence"
	))
	monkeypatch.setattr(ide_py_module, "recommended_extensions_path", lambda: "extensions.json")
	monkeypatch.setattr(ide_py_module, "recommended_extensions_text", lambda ids: str(ids))
	monkeypatch.setattr(extensions, "_extension_id", lambda: None)
	monkeypatch.setattr(extensions, "install_command", lambda name: f"pad --add {name}")
	monkeypatch.setattr(extensions, "installed", lambda: set())
	ids = list(machineai_py_module.declared_extensions(tmp_path))
	extensions.recommend(tmp_path, extension_ids=ids)
	assert not extensions.recommend(tmp_path, extension_ids=ids)

	def inspect():
		request = dependency_py_module.Inspection(root=tmp_path, environ={})
		machineai_py_module.manage_dependencies(request)
		return {check["name"]: check for check in request.checks}

	missing = inspect()
	assert missing["ignore files"]["status"] == "fail"
	assert missing["commands"]["status"] == "ok"
	assert missing["ide extensions"]["status"] == "fail"
	assert "pub.tool (Proofreader.mdai)" in missing["ide extensions"]["detail"]
	monkeypatch.setattr(extensions, "installed", lambda: {"pub.tool"})
	assert inspect()["ide extensions"]["status"] == "ok"

	def offline():
		raise ide_py_module.IdeError("No session")

	monkeypatch.setattr(extensions, "installed", offline)
	assert inspect()["ide extensions"]["status"] == "warn"


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

def _declare(root: Path, *, concept: str, text: str) -> None:
	(root / f"{concept}.mdai").write_text(
		f"# {concept}\n\n---\n\n## Introduces MachineAI Dependencies\n\n{text}\n", encoding="utf-8",
	)

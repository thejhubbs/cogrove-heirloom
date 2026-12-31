from pathlib import Path
from types import SimpleNamespace

import pytest

import py_bootstrap

import artifact_history_py_module
import concept_py_module
import dependency_py_module
import heading_hook_py_module
import ide_extension_management_py_module as extensions
import ide_py_module
import machineai_py_module
import py_lib_py_module
import version_control_py_module
import version_control_repository_py_module
from version_control_py_module import IgnoreGroup


pytestmark = pytest.mark.usefixtures("dependency_sections")


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# A library shares one folder. Its desk, its page and its reading room ask for
# programs, for editor extensions and for notes to stay out of the history.


# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------

# The desk, the page and the whole library each name an extension, one of them twice.
def test_an_extension_is_read_once_with_each_file_that_asks(tmp_path: Path) -> None:
	_declare(tmp_path, concept="Page", text="### IDE Extensions\n\n#### Pub.Tool\n\n#### pub.lint")
	_declare(tmp_path, concept="Desk", text="### IDE Extensions\n\n#### pub.tool")
	_declare(tmp_path, concept="Library", text="### IDE Extensions\n\n#### other.speller")

	assert dependency_py_module.named_paths(machineai_py_module.declared_extensions(tmp_path)) == {
		"other.speller": ["Library.mdai"],
		"pub.lint": ["Page.mdai"],
		"pub.tool": ["Desk.mdai", "Page.mdai"],
	}


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

# But somebody typed a line of their own into the ignore file, and the papers it keeps private would show up without it.
def test_a_line_no_page_asks_for_is_named_before_it_is_lost(tmp_path: Path) -> None:
	_declare(tmp_path, concept="Desk", text="### Version Control\n\n#### Ignores\n\n```\n*.draft\n```")
	version_control_repository_py_module.start_repository("dev", root=tmp_path)
	(tmp_path / ".gitignore").write_text("# Desk\n*.draft\n\n# Mine\n/Tax Papers/\n")
	version_control_py_module.commit_paths(["."], message="Keep my papers to myself", root=tmp_path)
	need, = (need for need in machineai_py_module.needs(py_lib_py_module.CommittedFiles(root=tmp_path)) if need.name == ".gitignore")
	with pytest.raises(dependency_py_module.DependencyError, match="takes out /Tax Papers/, so first ask on a page"):
		need.read()


# But the desk pasted an option in place of an ID.
def test_an_invalid_extension_names_the_file_that_asks(tmp_path: Path) -> None:
	_declare(tmp_path, concept="Desk", text="### IDE Extensions\n\n#### --bad.id")
	with pytest.raises(dependency_py_module.DeclarationError, match="Desk.mdai.*--bad.id"):
		machineai_py_module.declared_extensions(tmp_path)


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


# The desk explains its rule around the fence.
def test_only_the_fenced_lines_are_ignore_lines(tmp_path: Path) -> None:
	_declare(tmp_path, concept="Desk", text=(
		"### Version Control\n\n#### Ignores\n\nKeep these out.\n\n```\nkeep-me\n```\n\nnot a pattern"
	))
	assert machineai_py_module.declared_ignores(tmp_path) == [IgnoreGroup(concept="Desk", lines=("keep-me",))]


# But the entry is unfinished, or holds a line the ignore file would not.
@pytest.mark.parametrize(("text", "problem"), [
	("#### Ignores\n\n```\n*.draft", "needs a closed fence"),
	("#### Ignores\n\n*.draft", "needs a closed fence"),
	("#### Keep Searchable\n\n```\n*.draft\n```", "needs Ignores"),
	("#### Ignores\n\n```\n.env\n```\n\n#### Keep Searchable\n\n```\n/drafts/\n```", "holds '/drafts/' under Keep Searchable alone"),
	("#### Ignores\n\n```\n*.draft\n```\n\n#### Excludes\n\n```\n*.tmp\n```", "allows only Ignores"),
])
def test_an_entry_that_could_lose_an_ignore_line_names_its_file(tmp_path: Path, text: str, problem: str) -> None:
	_declare(tmp_path, concept="Drafts", text=f"### Version Control\n\n{text}")
	with pytest.raises(dependency_py_module.DeclarationError, match="Drafts.mdai:5: " + problem):
		machineai_py_module.declared_ignores(tmp_path)


# The page writes the publisher's name another way. The editor recommends each extension once.
def test_the_editor_recommends_every_declared_extension_and_nothing_else(tmp_path: Path, monkeypatch) -> None:
	monkeypatch.setattr(ide_py_module, "_recommended_extensions_spans", lambda: ("/.pad/wanted.json", "wanted"))
	_declare(tmp_path, concept="Page", text="### IDE Extensions\n\n#### team.other\n\n#### publisher.speller")
	_declare(tmp_path, concept="Desk", text="### IDE Extensions\n\n#### Publisher.Speller")
	needs = {need.name: need for need in machineai_py_module.needs(SimpleNamespace(root=tmp_path, paths=()))}
	recommended = needs[".pad/wanted.json"]
	assert recommended.read() == '{\n\t"wanted": [\n\t\t"Publisher.Speller",\n\t\t"team.other"\n\t]\n}\n'
	for path in tmp_path.iterdir():
		path.unlink()
	assert recommended.read() == '{\n\t"wanted": []\n}\n'


# A recommended extension can be missing even when all the local files agree.
def test_the_editor_has_to_confirm_the_recommendation(tmp_path: Path, monkeypatch) -> None:
	_declare(tmp_path, concept="Proofreader", text=(
		"### IDE Extensions\n\n#### pub.tool\n\n### Version Control\n\n#### Ignores\n\nmissing fence"
	))
	monkeypatch.setattr(ide_py_module, "recommended_extensions_path", lambda: "extensions.json")
	monkeypatch.setattr(ide_py_module, "recommended_extensions_text", lambda ids: str(ids))
	monkeypatch.setattr(ide_py_module, "install_extension_line", lambda name: ["pad", "--add", name])
	monkeypatch.setattr(extensions, "installed", lambda: set())
	(tmp_path / "extensions.json").write_text("['pub.tool']")
	needs = {need.name: need for need in machineai_py_module.needs(SimpleNamespace(root=tmp_path, paths=()))}

	def seen(name: str) -> tuple[str, str]:
		return needs[name].check(needs[name].read())

	assert seen("extensions.json")[0] == seen("commands")[0] == "ok"
	with pytest.raises(dependency_py_module.DeclarationError, match="Proofreader.mdai:.: needs a closed fence"):
		seen(".gitignore")
	status, detail = seen("ide extensions")
	assert status == "fail" and "pub.tool (Proofreader.mdai)" in detail
	monkeypatch.setattr(extensions, "installed", lambda: {"pub.tool"})
	assert seen("ide extensions")[0] == "ok"

	def offline():
		raise ide_py_module.IdeError("No session")

	monkeypatch.setattr(extensions, "installed", offline)
	assert seen("ide extensions")[0] == "warn"


# ---------------------------------------------------------------------------
# Private Unit Tests
# ---------------------------------------------------------------------------

# The needs reach every edge.


# ---------------------------------------------------------------------------
# Integration Tests
# ---------------------------------------------------------------------------

# The Standard of a Concept asks on its behalf, and the lines stand under the name of the Concept.
def test_an_ignore_line_stands_under_the_concept_that_asks(monkeypatch) -> None:
	monkeypatch.setattr(heading_hook_py_module, "collect", lambda hook, **_: [{
		"concept": "Book", "path": "Book Standard.mdai", "line": 5, "mdai_heading": "Introduces MachineAI Dependencies",
		"answer": "### Version Control\n\n#### Ignores\n\n```\n*.draft\n```",
	}])
	assert machineai_py_module.declared_ignores(py_bootstrap.GROVE_FOLDER_ROOT) == [IgnoreGroup(concept="Book", lines=("*.draft",))]


# But a private file asks, and its line would reach the shared history.
def test_private_ignore_patterns_never_reach_shared_files(monkeypatch) -> None:
	def answers(hook, **_):
		return [{"concept": "Secret", "path": "Subconcepts/Cultivar/Instances/Book/Artifacts/Secret/Secret.mdai", "line": 5,
			"mdai_heading": "Introduces MachineAI Dependencies", "answer": "### Version Control\n\n#### Ignores\n\n```\n*.secret\n```"}]

	monkeypatch.setattr(heading_hook_py_module, "collect", answers)
	with pytest.raises(dependency_py_module.DeclarationError, match="private"):
		machineai_py_module.declared_ignores(py_bootstrap.GROVE_FOLDER_ROOT)


# A person's own notes need a newer Node and a loom. Their machine is asked for both, and no shared file learns of them.
def test_a_private_minimum_never_reaches_shared_files(monkeypatch) -> None:
	monkeypatch.setattr(heading_hook_py_module, "collect", lambda hook, **_: [
		{"concept": path.stem, "path": path.as_posix(), "line": 5, "mdai_heading": "Introduces MachineAI Dependencies",
			"answer": f"### Commands\n\n#### node\n\n{node}\n\n#### loom\n\n{loom}"}
		for path, node, loom in (
			(Path("Page.mdai"), ">=22", ""), (Path("Subconcepts/Cultivar/Instances/Book/Artifacts/Notes/Notes.mdai"), ">=24", ">=3"),
		)
	])
	root = py_bootstrap.GROVE_FOLDER_ROOT
	assert machineai_py_module.minimum(root, name="node", file=".nvmrc") == "22"
	with pytest.raises(dependency_py_module.DeclarationError, match="weave.toml needs a minimum for loom, and no shared file gives one"):
		machineai_py_module.minimum(root, name="loom", file="weave.toml")
	commands, = (need for need in machineai_py_module.needs(SimpleNamespace(root=root, paths=())) if need.name == "commands")
	assert "loom not found on PATH (Page.mdai, Subconcepts/Cultivar/Instances/Book/Artifacts/Notes/Notes.mdai)" in commands.check(commands.read())[1]


# A person's own notes ask for one more extension. Their editor recommends it, and the shared files stay as they are.
def test_the_recommendations_follow_a_private_file(test_grove: Path, tmp_path: Path) -> None:
	path = ide_py_module.recommended_extensions_path()

	def refresh() -> set[str]:
		ids = list(dependency_py_module.named_paths(machineai_py_module.declared_extensions(test_grove)))
		need, = (need for need in machineai_py_module.needs(py_lib_py_module.CommittedFiles()) if need.name == path)
		assert need.check(need.read())[0] == "warn"
		assert need.prepare(need.read(), tmp_path)() == [path]
		assert need.check(need.read())[0] == "ok"
		assert (test_grove / path).read_text() == ide_py_module.recommended_extensions_text(ids)
		assert not version_control_py_module.uncommitted_paths()
		return set(ids)

	shared = refresh()
	notes = concept_py_module.Concept.parse("Codex Harness").collector("Artifacts") / "Codex Harness Artifact/Codex Harness Artifact.mdai"
	notes.parent.mkdir(parents=True)
	notes.write_text(
		"# Codex Harness Artifact\n\n---\n\n## Introduces `@MachineAI` Dependencies\n\n"
		"`@MachineAI - Provides a Heading Hook - Introduces MachineAI Dependencies`\n\n### IDE Extensions\n\n#### reader.tool\n"
	)
	rel = notes.relative_to(test_grove).as_posix()
	artifact_history_py_module.commit_paths([rel], message="Use the reader")
	assert refresh() == shared | {"reader.tool"}
	notes.unlink()
	artifact_history_py_module.commit_paths([rel], message="Remove the reader")
	assert refresh() == shared


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

def _declare(root: Path, *, concept: str, text: str) -> None:
	(root / f"{concept}.mdai").write_text(
		f"# {concept}\n\n---\n\n## Introduces MachineAI Dependencies\n\n{text}\n", encoding="utf-8",
	)

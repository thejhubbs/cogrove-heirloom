from pathlib import Path

import pytest

import py_bootstrap
import artifact_history_py_module
import command_py_module
import concept_py_module
import dependency_py_module
import machineai_py_module
import stub_artifacts_py_module
import version_control_py_module
import coding_agent_harness_py_module as harness
import coding_agent_harness_connector_py_module as connectors
import coding_agent_harness_detection_py_module as detection
import coding_agent_harness_ide_extension_py_module as extension
import coding_agent_harness_model_tier_py_module as models


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# A Grove runs unattended work with the harness marked Default. A person tries the other
# for one request, moves the mark, or arrives before setup is complete.


# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------

def test_each_declared_harness_has_its_own_file() -> None:
	instances = harness.supported_instances()
	assert instances.keys() == {"Claude Code Harness", "Codex Harness"}
	for name, path in instances.items():
		assert path.is_file() and path.stem == name


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

# Choosing one request leaves the default alone.
def test_an_explicit_choice_is_local_to_one_request(choices: Path) -> None:
	assert harness.instance_path().stem == "Claude Code Harness"
	assert harness.instance_path(preference="  coDEX ").stem == "Codex Harness"
	assert harness.instance_path().stem == "Claude Code Harness"
	assert _file(choices, name="Claude Code").read_text().endswith("## Default\n")


# More than one mark is allowed. An explicit choice also works with no mark.
def test_several_marks_allow_any_marked_harness(choices: Path) -> None:
	_mark(choices, name="Codex")
	assert harness.instance_path().stem == "Claude Code Harness"
	_save(choices)
	assert harness.instance_path().stem in {"Claude Code Harness", "Codex Harness"}
	assert harness.instance_path(preference="Codex").stem == "Codex Harness"


# A typo on the command line must never send work to another harness.
@pytest.mark.parametrize("name", ["", "Code", "Claide Code"])
def test_an_unknown_choice_stops_the_request(choices: Path, *, name: str) -> None:
	with pytest.raises(harness.CodingAgentHarnessError, match="Unknown harness"):
		harness.instance_path(preference=name)


@pytest.mark.parametrize("contents", [None, "# Claude Code Harness Artifact\n\n---\n", "# Test\n\n---\n\n## Notes\n\n### Default\n"])
def test_only_the_default_needs_setup(choices: Path, contents: str | None) -> None:
	file = _file(choices, name="Claude Code")
	if contents is None:
		file.unlink()
	else:
		file.write_text(contents)
	assert harness.instance_path().stem == "Claude Code Harness"
	_save(choices)
	with pytest.raises(harness.CodingAgentHarnessError, match="Add ## Default"):
		harness.instance_path()
	assert harness.instance_path(preference="Codex Harness").is_file()


# ---------------------------------------------------------------------------
# Integration Tests
# ---------------------------------------------------------------------------

def test_templates_and_stubs_ask_for_nothing_and_filing_one_harness_adds_only_its_tools(test_grove: Path) -> None:
	stub_artifacts_py_module.stub_artifacts(root=test_grove)
	for name, command, extension_id in (
		("Claude Code Harness", "claude", "anthropic.claude-code"),
		("Codex Harness", "codex", "openai.chatgpt"),
	):
		artifact = concept_py_module.path_to_file(f"{name} Artifact")
		stub = artifact.read_text(encoding="utf-8")
		template = concept_py_module.path_to_file(f"{name} File Template").read_text(encoding="utf-8")
		filed = template.split("```mdai\n")[1].split("\n---\n\n## Default")[0]
		artifact.write_text(filed.rstrip() + "\n", encoding="utf-8")
		rel = artifact.relative_to(test_grove).as_posix()
		artifact_history_py_module.commit_paths([rel], message="File the harness")
		commands = {item.name: item.paths for item in command_py_module.combined(machineai_py_module.declared_commands(test_grove))}
		extensions = dependency_py_module.named_paths(machineai_py_module.declared_extensions(test_grove))
		assert set(commands) & {"codex", "claude"} == {command}
		assert set(extensions) & {"openai.chatgpt", "anthropic.claude-code"} == {extension_id}
		assert commands[command] == tuple(extensions[extension_id]) == (artifact.relative_to(test_grove).as_posix(),)
		artifact.write_text(stub, encoding="utf-8")
		artifact_history_py_module.commit_paths([rel], message="Clear the harness")
	assert not {"codex", "claude"}.intersection(item.name for item in machineai_py_module.declared_commands(test_grove))


# Changing the default affects new work while the running harness remains a fact.
def test_the_default_guides_each_choice_except_the_running_harness(choices: Path) -> None:
	env = {"CODEX_THREAD_ID": "current"}
	assert detection.detected_instance(env).stem == "Codex Harness"
	assert models.model_for("Coding").harness == "Claude Code Harness"
	assert extension.extension_id() == "anthropic.claude-code"
	assert connectors.connectors_address() == connectors.connectors_address(preference="Claude Code")
	assert extension.ide_chat_link("Read it.") is not None
	_file(choices, name="Claude Code").unlink()
	_mark(choices, name="Codex")
	assert harness.instance_path().stem == "Claude Code Harness"
	_save(choices)
	assert models.model_for("Coding").harness == "Codex Harness"
	assert extension.extension_id() == "openai.chatgpt"
	assert connectors.connectors_address() == connectors.connectors_address(preference="Codex")
	assert extension.ide_chat_link("Read it.") is None
	assert extension.extension_id(preference="Claude Code") == "anthropic.claude-code"
	assert detection.detected_instance(env).stem == "Codex Harness"


def test_each_use_of_a_harness_follows_its_commit(test_grove: Path) -> None:
	path = concept_py_module.path_to_file("Codex Harness")
	text = path.read_text().replace("CODEX_THREAD_ID", "OTHER_THREAD")
	text = text.replace("`medium`", "`high`").replace("openai.chatgpt", "other.editor")
	path.write_text(text.replace("https://chatgpt.com/apps", "https://example.org/settings"))
	assert detection.detected_instance({"CODEX_THREAD_ID": "current"}).stem == path.stem
	assert models.model_for("Assistant", preference="Codex").effort == "medium"
	assert extension.extension_id(preference="Codex") == "openai.chatgpt"
	assert connectors.connectors_address(preference="Codex") == "https://chatgpt.com/apps"
	version_control_py_module.commit_paths([path.relative_to(test_grove).as_posix()], message="Change the harness")
	assert detection.detected_instance({"OTHER_THREAD": "current"}) == path
	assert models.model_for("Assistant", preference="Codex").effort == "high"
	assert extension.extension_id(preference="Codex") == "other.editor"
	assert connectors.connectors_address(preference="Codex") == "https://example.org/settings"


# A filed harness outside the declaration cannot answer a request.
def test_only_declared_harnesses_can_be_chosen(promise_facet: Path) -> None:
	promise_facet.write_text("# Coding Agent Harness\n\n---\n\n## Support\n\nUse `@Codex Harness`.\n")
	assert harness.instance_path(preference="Claude Code").stem == "Claude Code Harness"
	_commit_support(promise_facet)
	assert harness.instance_path(preference="Codex").stem == "Codex Harness"
	with pytest.raises(harness.CodingAgentHarnessError, match="Unknown harness"):
		harness.instance_path(preference="Claude Code")


@pytest.mark.parametrize(
	("support", "message"),
	[
		("", "Cannot read"),
		("## Support\n\nChoose a harness.", "names no harnesses"),
		("## Support\n\n`@Codex Harness`\n\n`@Codex Harness`", "repeated harness"),
	],
)
def test_an_invalid_declaration_stops_the_request(promise_facet: Path, support: str, message: str) -> None:
	promise_facet.write_text(f"# Coding Agent Harness\n\n---\n\n{support}\n")
	_commit_support(promise_facet)
	with pytest.raises(harness.CodingAgentHarnessError, match=message):
		harness.instance_path(preference="Codex")


# A support declaration cannot point outside its own Instances collector.
def test_an_unfiled_harness_cannot_be_selected(promise_facet: Path) -> None:
	promise_facet.write_text("# Coding Agent Harness\n\n---\n\n## Support\n\n`@Other Harness`\n")
	_commit_support(promise_facet)
	with pytest.raises(harness.CodingAgentHarnessError, match="Other Harness"):
		harness.instance_path(preference="Other")


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

def _file(choices: Path, *, name: str) -> Path:
	title = f"{name} Harness Artifact"
	return choices / f"{name} Harness" / "Artifacts" / title / f"{title}.mdai"


def _mark(choices: Path, *, name: str) -> None:
	file = _file(choices, name=name)
	file.parent.mkdir(parents=True, exist_ok=True)
	file.write_text(f"# {file.stem}\n\n---\n\n## Default\n")


@pytest.fixture
def promise_facet(test_grove: Path) -> Path:
	return concept_py_module.path_to_file("Coding Agent Harness")


def _commit_support(promise_facet: Path) -> None:
	rel = promise_facet.relative_to(py_bootstrap.GROVE_FOLDER_ROOT).as_posix()
	version_control_py_module.commit_paths([rel], message="Choose which harnesses to support")


@pytest.fixture
def choices(promise_facet: Path) -> Path:
	choices = promise_facet.parent / "Instances"
	_mark(choices, name="Claude Code")
	_save(choices)
	return choices


def _save(choices: Path) -> None:
	paths = [_file(choices, name=name) for name in ("Claude Code", "Codex")]
	artifact_history_py_module.commit_paths(
		[path.relative_to(py_bootstrap.GROVE_FOLDER_ROOT).as_posix() for path in paths], message="Set default",
	)

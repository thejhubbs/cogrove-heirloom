from pathlib import Path

import pytest

import coding_agent_harness_py_module as harness
import coding_agent_harness_connector_py_module as connectors
import coding_agent_harness_detection_py_module as detection
import coding_agent_harness_ide_extension_py_module as extension
import coding_agent_harness_model_tier_py_module as models


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# A Grove runs unattended work with its first harness. A person tries the other
# for one request, swaps their order, or arrives before setup is complete.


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

# Choosing one request leaves the first entry, and the next default, alone.
def test_an_explicit_choice_is_local_to_one_request(order: Path) -> None:
	assert harness.instance_path().stem == "Claude Code Harness"
	assert harness.instance_path(preference="  coDEX ").stem == "Codex Harness"
	assert harness.instance_path().stem == "Claude Code Harness"
	assert order.read_text() == _ORDER


# A move in the list takes effect without a restart or a change to the numbers.
def test_the_top_line_chooses_the_default(order: Path) -> None:
	first, second = _ORDER.splitlines(keepends=True)[-2:]
	order.write_text(_ORDER.replace(first + second, second + first))
	assert harness.instance_path().stem == "Codex Harness"
	assert harness.instance_path(preference="claude code harness").stem == "Claude Code Harness"


# A typo on the command line must never send work to another harness.
@pytest.mark.parametrize("name", ["", "Code", "Claide Code"])
def test_an_unknown_choice_stops_the_request(order: Path, name: str) -> None:
	with pytest.raises(harness.CodingAgentHarnessError, match="Unknown harness"):
		harness.instance_path(preference=name)


# A fresh checkout can still ask by name until its preference is filled in.
@pytest.mark.parametrize("contents", [None, "# Coding Agent Harness Artifact\n\n---\n"])
def test_only_the_default_needs_setup(order: Path, contents: str | None) -> None:
	if contents is None:
		order.unlink()
	else:
		order.write_text(contents)
	with pytest.raises(harness.CodingAgentHarnessError, match="Fill"):
		harness.instance_path()
	assert harness.instance_path(preference="Codex Harness").is_file()


# A half-edited list must not silently change what future runs use.
@pytest.mark.parametrize("line", ["", "2. `@Claude Code Harness`", "2. `@Other Harness`", "Codex"])
def test_an_incomplete_or_invalid_order_is_refused(order: Path, line: str) -> None:
	order.write_text(_ORDER.replace("2. `@Codex Harness`", line))
	with pytest.raises(harness.CodingAgentHarnessError, match="Artifact"):
		harness.instance_path()


# ---------------------------------------------------------------------------
# Integration Tests
# ---------------------------------------------------------------------------

# Changing the default affects new work while the running harness remains a fact.
def test_one_preference_orders_every_choice(order: Path) -> None:
	env = {"CODEX_THREAD_ID": "current"}
	assert detection.detected_instance(env).stem == "Codex Harness"
	assert models.model_for("Coding").harness == "Claude Code Harness"
	assert extension.extension_id() == "anthropic.claude-code"
	assert connectors.connectors_address() == connectors.connectors_address(preference="Claude Code")
	assert harness.terminal_chat_link("Read it.") is not None
	first, second = _ORDER.splitlines(keepends=True)[-2:]
	order.write_text(_ORDER.replace(first + second, second + first))
	assert models.model_for("Coding").harness == "Codex Harness"
	assert extension.extension_id() == "openai.chatgpt"
	assert connectors.connectors_address() == connectors.connectors_address(preference="Codex")
	assert harness.terminal_chat_link("Read it.") is None
	assert extension.extension_id(preference="Claude Code") == "anthropic.claude-code"
	assert detection.detected_instance(env).stem == "Codex Harness"


# A filed harness outside the declaration cannot answer a request.
def test_only_declared_harnesses_can_be_chosen(spec: Path) -> None:
	spec.write_text("# Coding Agent Harness\n\n---\n\n## Support\n\nUse `@Codex Harness`.\n")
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
def test_an_invalid_declaration_stops_the_request(spec: Path, support: str, message: str) -> None:
	spec.write_text(f"# Coding Agent Harness\n\n---\n\n{support}\n")
	with pytest.raises(harness.CodingAgentHarnessError, match=message):
		harness.instance_path(preference="Codex")


# A support declaration cannot point outside its own Instances collector.
def test_an_unfiled_harness_cannot_be_selected(spec: Path) -> None:
	spec.write_text("# Coding Agent Harness\n\n---\n\n## Support\n\n`@Other Harness`\n")
	with pytest.raises(harness.CodingAgentHarnessError, match="Other Harness"):
		harness.instance_path(preference="Other")


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

_ORDER = """# Coding Agent Harness Artifact

---

## Preference

1. `@Claude Code Harness`
2. `@Codex Harness`
"""


@pytest.fixture
def spec(tmp_path: Path, monkeypatch) -> Path:
	path = tmp_path / "Coding Agent Harness.mdai"
	monkeypatch.setattr(harness, "_SPEC", path)
	return path


@pytest.fixture
def order(tmp_path: Path, monkeypatch) -> Path:
	path = tmp_path / "Coding Agent Harness Artifact.mdai"
	path.write_text(_ORDER)
	monkeypatch.setattr(harness, "_PREFERENCE", path)
	return path

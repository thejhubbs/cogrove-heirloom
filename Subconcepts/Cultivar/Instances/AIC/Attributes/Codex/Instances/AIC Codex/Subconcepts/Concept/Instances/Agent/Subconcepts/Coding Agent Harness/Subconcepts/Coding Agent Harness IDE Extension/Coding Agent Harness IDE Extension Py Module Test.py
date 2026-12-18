import pytest

import coding_agent_harness_ide_extension_py_module as extension
import coding_agent_harness_py_module as harness
import py_bootstrap


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# Both harnesses have editor extensions. A prompt link is useful only where the
# chosen destination can open it without sending it.


# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(("choice", "identity"), [
	("Claude Code", "anthropic.claude-code"), ("Codex", "openai.chatgpt"),
])
def test_the_extension_id_identifies_the_chosen_harness(choice: str, identity: str) -> None:
	assert extension.extension_id(preference=choice) == identity


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

# The editor constructs the link. Its destination receives the prompt encoded once.
def test_an_ide_chat_link_leaves_the_prompt_ready_for_review(monkeypatch) -> None:
	def _link(extension_id: str, *, destination: str) -> str:
		assert extension_id == "anthropic.claude-code"
		assert destination == "open?prompt=%60%40Walk%60%0Aa%20%26%20b%3F%23%25%2F"
		return "padlink://chat/ready"

	monkeypatch.setattr(extension.ide_launch_py_module, "extension_link", _link)
	assert extension.ide_chat_link("`@Walk`\na & b?#%/", preference="Claude Code") == "padlink://chat/ready"


# A terminal link carries the Grove as well as the prompt.
def test_a_terminal_chat_link_quotes_each_value_once(tmp_path, monkeypatch) -> None:
	root = tmp_path / "Tea Shop"
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", root)
	encoded = str(root).replace("/", "%2F").replace(" ", "%20")
	link = harness.terminal_chat_link("Walk & read?", preference="Claude Code")
	assert link == f"claude-cli://open?cwd={encoded}&q=Walk%20%26%20read%3F"


# An unavailable shortcut is absent even when the other harness has one.
@pytest.mark.parametrize("link", [extension.ide_chat_link, harness.terminal_chat_link])
def test_a_link_is_offered_only_where_it_can_work(link) -> None:
	assert link("Demo", preference="Codex") is None
	assert link("x" * 5001, preference="Claude Code") is None
	assert link("x" * 5000, preference="Claude Code") is not None

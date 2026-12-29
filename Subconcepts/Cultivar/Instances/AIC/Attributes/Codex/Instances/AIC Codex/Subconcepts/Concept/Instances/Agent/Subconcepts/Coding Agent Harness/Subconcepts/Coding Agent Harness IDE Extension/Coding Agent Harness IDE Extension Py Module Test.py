import pytest

import coding_agent_harness_ide_extension_py_module as extension
from coding_agent_harness_py_module import CodingAgentHarnessError
import ide_py_module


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


# An unavailable shortcut is absent even when the other harness has one.
def test_a_link_is_offered_only_where_it_can_work() -> None:
	assert extension.ide_chat_link("Demo", preference="Codex") is None
	assert extension.ide_chat_link("x" * 5001, preference="Claude Code") is None
	assert extension.ide_chat_link("x" * 5000, preference="Claude Code") is not None


# A caller can still deliver the notification when the editor cannot supply a link.
def test_a_missing_url_scheme_reaches_the_caller_as_a_harness_error(monkeypatch) -> None:
	def missing_scheme():
		raise ide_py_module.IdeError("Missing URL scheme")

	monkeypatch.setattr(ide_py_module, "url_scheme", missing_scheme)
	with pytest.raises(CodingAgentHarnessError, match="Missing URL scheme"):
		extension.ide_chat_link("Review the brief.", preference="Claude Code")

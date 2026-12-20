from pathlib import Path

import pytest

import coding_agent_harness_detection_py_module as detection


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# A process in an editor terminal can have no parent harness, one clear parent,
# or signs inherited from two. A dispatched child must identify itself.


# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(("key", "name"), [
	("CLAUDE_CODE_CHILD_SESSION", "Claude Code Harness"),
	("CODEX_THREAD_ID", "Codex Harness"),
])
def test_only_the_running_harness_answers(key: str, name: str) -> None:
	path = detection.detected_instance({key: "1", "CLAUDECODE": "1"})
	assert path is not None and path.stem == name


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

# An editor flag, a blank signal or two live signals cannot settle the question.
@pytest.mark.parametrize("env", [
	{}, {"CLAUDECODE": "1"}, {"CLAUDE_CODE_CHILD_SESSION": " "},
	{"CODEX_THREAD_ID": " ", "CLAUDECODE": "1"},
	{"CLAUDE_CODE_CHILD_SESSION": "1", "CODEX_THREAD_ID": "parent"},
])
def test_no_single_match_is_unknown(env: dict) -> None:
	assert detection.detected_instance(env) is None
	assert "Coding Agent Harness" in detection.not_detected_warning()


# The child gets the ordinary environment and no identity borrowed from its parent.
def test_the_child_can_identify_itself() -> None:
	parent = {"CODEX_THREAD_ID": "1", "PATH": "bin", "_DISPATCH_AN_AGENT_DEPTH": "1"}
	child = detection.child_environment(parent)
	assert child == {"PATH": "bin", "_DISPATCH_AN_AGENT_DEPTH": "1"}
	assert "CODEX_THREAD_ID" in parent
	child["CLAUDE_CODE_CHILD_SESSION"] = "2"
	assert detection.detected_instance(child).stem == "Claude Code Harness"


def test_check_grove_reports_the_running_harness_or_warns(tmp_path: Path) -> None:
	assert detection.check_grove(root=tmp_path, environ={}) == ("warn", detection.not_detected_warning())
	assert detection.check_grove(root=tmp_path, environ={"CODEX_THREAD_ID": "1"}) == ("ok", "Codex Harness")

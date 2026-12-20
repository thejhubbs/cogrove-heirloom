from pathlib import Path

import pytest

import dispatch_an_agent_py_module
import dispatch_an_agent_py_script
import coding_agent_harness_headless_run_py_module as headless_run


@pytest.fixture
def skill_stub(monkeypatch) -> None:
	monkeypatch.setattr(
		dispatch_an_agent_py_module,
		"_resolve_skill",
		lambda skill: f"{skill} Skill",
	)


@pytest.fixture
def harness_run(monkeypatch) -> dict:
	captured: dict = {}

	def fake_run(*, prompt, tier, environ, timeout, preference):
		captured.update(prompt=prompt, tier=tier, environ=environ, timeout=timeout, preference=preference)
		return headless_run.Reply(
			ok=True, text="done", ai_session_id="s", model="m", raw={"any": "thing"}, exit_code=0, stderr=""
		)

	monkeypatch.setattr(headless_run, "run_headless", fake_run)
	return captured


def test_dispatch_gives_the_harness_its_prompt_and_tier(skill_stub, harness_run) -> None:
	result = dispatch_an_agent_py_module.dispatch_an_agent(concept="Book", environ={})
	assert result == {
		"ok": True,
		"text": "done",
		"ai_session_id": "s",
		"model": "m",
		"raw": {"any": "thing"},
		"exit_code": 0,
		"stderr": "",
	}
	assert harness_run["prompt"] == "You were dispatched to work without the user present. Invoke `@Book Skill`."
	assert harness_run["tier"] == dispatch_an_agent_py_module.DEFAULT_TIER
	assert harness_run["preference"] is None
	assert harness_run["timeout"] == dispatch_an_agent_py_module.DEFAULT_TIMEOUT


# A nested dispatch follows the running harness. An explicit choice takes precedence.
@pytest.mark.parametrize(("choice", "expected"), [(None, "Parent Harness"), ("Other", "Other")])
def test_dispatch_owns_alignment_with_the_parent(
	skill_stub, harness_run, monkeypatch, choice: str | None, expected: str
) -> None:
	monkeypatch.setattr(
		dispatch_an_agent_py_module.harness_detection, "detected_instance", lambda env: Path("Parent Harness.mdai")
	)
	dispatch_an_agent_py_module.dispatch_an_agent(concept="Book", environ={}, preference=choice)
	assert harness_run["preference"] == expected


# A command-line preference reaches the same dispatch as a module call.
def test_the_script_passes_the_explicit_choice(skill_stub, harness_run) -> None:
	assert dispatch_an_agent_py_script.main(["--concept", "Book", "--preference", "Chosen"]) == 0
	assert harness_run["preference"] == "Chosen"


def test_arguments_tier_and_timeout_reach_the_harness(skill_stub, harness_run) -> None:
	dispatch_an_agent_py_module.dispatch_an_agent(
		concept="Book", arguments={"chapter": 1}, tier="Review", timeout=0, environ={}
	)
	assert harness_run["prompt"] == (
		'You were dispatched to work without the user present. Invoke `@Book Skill` with the following arguments: {"chapter":1}.'
	)
	assert harness_run["tier"] == "Review"
	assert harness_run["timeout"] is None


def test_the_child_environment_is_the_callers_and_marks_its_depth(monkeypatch, skill_stub, harness_run) -> None:
	monkeypatch.setenv("DISPATCH_AN_AGENT_TEST_PROCESS_ONLY", "1")
	dispatch_an_agent_py_module.dispatch_an_agent(
		concept="Book",
		environ={"DISPATCH_AN_AGENT_TEST_CALLER_ONLY": "1", "_DISPATCH_AN_AGENT_DEPTH": "2"},
	)
	assert harness_run["environ"]["DISPATCH_AN_AGENT_TEST_CALLER_ONLY"] == "1"
	assert harness_run["environ"]["_DISPATCH_AN_AGENT_DEPTH"] == "3"
	assert harness_run["prompt"].startswith("You were dispatched")
	assert "DISPATCH_AN_AGENT_TEST_PROCESS_ONLY" not in harness_run["environ"]


def test_depth_limit_refuses(skill_stub, harness_run) -> None:
	with pytest.raises(RuntimeError, match="Recursion depth limit"):
		dispatch_an_agent_py_module.dispatch_an_agent(
			concept="Book", environ={"_DISPATCH_AN_AGENT_DEPTH": "5"}
		)
	assert harness_run == {}


def test_arguments_must_be_an_object(skill_stub, harness_run) -> None:
	with pytest.raises(ValueError, match="JSON object"):
		dispatch_an_agent_py_module.dispatch_an_agent(concept="Book", arguments=[1], environ={})


def test_skill_resolves_to_its_skill_facet_before_dispatch(harness_run) -> None:
	assert dispatch_an_agent_py_module._resolve_skill("Review The System") == "Review The System Skill"
	with pytest.raises(RuntimeError, match="Check a Grove Skill"):
		dispatch_an_agent_py_module._resolve_skill("Check a Grove")
	missing = "Nowhere 4718"
	with pytest.raises(RuntimeError, match=f"{missing} Skill"):
		dispatch_an_agent_py_module.dispatch_an_agent(concept=missing, environ={})
	assert harness_run == {}

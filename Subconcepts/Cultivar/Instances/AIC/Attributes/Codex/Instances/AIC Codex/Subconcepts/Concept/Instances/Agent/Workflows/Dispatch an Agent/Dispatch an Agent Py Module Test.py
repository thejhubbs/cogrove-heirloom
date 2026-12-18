import pytest

import dispatch_an_agent_py_module
import coding_agent_harness_py_module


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

	def fake_run(*, prompt, tier, environ, timeout):
		captured.update(prompt=prompt, tier=tier, environ=environ, timeout=timeout)
		return coding_agent_harness_py_module.Reply(
			ok=True, text="done", ai_session_id="s", model="m", raw={"any": "thing"}, exit_code=0, stderr=""
		)

	monkeypatch.setattr(coding_agent_harness_py_module, "run_headless", fake_run)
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
	assert harness_run["prompt"] == "Invoke `@Book Skill`."
	assert harness_run["tier"] == dispatch_an_agent_py_module.DEFAULT_TIER
	assert harness_run["timeout"] == dispatch_an_agent_py_module.DEFAULT_TIMEOUT


def test_arguments_tier_and_timeout_reach_the_harness(skill_stub, harness_run) -> None:
	dispatch_an_agent_py_module.dispatch_an_agent(
		concept="Book", arguments={"chapter": 1}, tier="Review", timeout=0, environ={}
	)
	assert harness_run["prompt"] == 'Invoke `@Book Skill` with the following arguments: {"chapter":1}.'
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

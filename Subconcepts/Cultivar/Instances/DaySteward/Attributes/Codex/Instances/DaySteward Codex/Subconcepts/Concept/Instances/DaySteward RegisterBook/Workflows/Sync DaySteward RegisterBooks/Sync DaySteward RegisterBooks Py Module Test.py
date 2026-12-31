import json

import pytest

import py_bootstrap

import artifact_history_py_module
import version_control_repository_py_module
import daysteward_alert_py_module
import daysteward_registerbook_source_py_module
import dispatch_an_agent_py_module
import sync_daysteward_registerbooks_py_module
import sync_daysteward_registerbooks_py_script
import system_probe_py_module

_RECORD = "# Team Calendar\n\n---\n\n## DaySteward Calendar Preferences\n\nEach standup.\n\n---\n\n## Sync State\n\n### Last Successful Read\n\n2026-11-10T15:00:00\n"


@pytest.fixture
def grove(tmp_path, monkeypatch):
	version_control_repository_py_module.start_repository("dev", root=tmp_path)
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", tmp_path)
	calls: dict = {"dispatches": [], "alerts": [], "records": []}

	def _dispatch_an_agent(**given) -> dict:
		calls["dispatches"].append(given)
		return {"ok": True, "text": "Two sources read.", "stderr": "", "exit_code": 0}

	def _fire_alert(alert: dict) -> dict:
		calls["alerts"].append(alert)
		return {"shown": True, "why": None}

	monkeypatch.setattr(daysteward_registerbook_source_py_module, "records", lambda: calls["records"])
	scanned = [
		{
			"concept": "DaySteward Calendar", "concept_kind": "variant",
			"parent_concept": "DaySteward RegisterBook", "facet": "promise_facet",
		}
	]
	monkeypatch.setattr(system_probe_py_module, "scan_system_probe_records", lambda: scanned)
	monkeypatch.setattr(dispatch_an_agent_py_module, "dispatch_an_agent", _dispatch_an_agent)
	monkeypatch.setattr(daysteward_alert_py_module, "fire_alert", _fire_alert)
	calls["folder"] = tmp_path
	return calls


def _source(grove: dict, *, name: str, text: str = _RECORD) -> None:
	rel = f"{py_bootstrap.CULTIVAR_INSTANCES}/DaySteward/Artifacts/{name}/{name}.mdai"
	path = grove["folder"] / rel
	path.parent.mkdir(parents=True)
	path.write_text(text.replace("Team Calendar", name), encoding="utf-8")
	artifact_history_py_module.commit_paths([rel], message="Set up a source")
	grove["records"].append({"name": name, "kind": "DaySteward Feed Source", "path": rel})


def test_a_grove_with_no_source_dispatches_nothing(grove) -> None:
	assert sync_daysteward_registerbooks_py_module.sync_all() == {
		"dispatched": False,
		"ok": True,
		"why": "No source is set up, so there is nothing to sync.",
	}
	assert (grove["dispatches"], grove["alerts"]) == ([], [])


def test_the_skill_is_dispatched_to_one_agent_under_the_hour_a_tick_gives(grove) -> None:
	_source(grove, name="Team Calendar")
	assert sync_daysteward_registerbooks_py_module.sync_all() == {"dispatched": True, "ok": True, "text": "Two sources read."}
	assert grove["dispatches"] == [
		{
			"concept": "Sync DaySteward RegisterBooks",
			"arguments": {},
			"tier": "Assistant",
			"timeout": 3000,
		}
	]
	assert grove["alerts"] == []


@pytest.mark.parametrize(
	"reply, why",
	[
		({"ok": False, "text": "", "stderr": "login\n expired", "exit_code": 1}, "login expired"),
		({"ok": False, "text": "I could not finish.", "stderr": "", "exit_code": 1}, "I could not finish."),
		({"ok": False, "text": "", "stderr": "", "exit_code": 3}, "The `@Agent` ended with exit code 3."),
	],
)
def test_a_dispatch_that_ends_badly_fires_an_alert(grove, monkeypatch, reply, why) -> None:
	_source(grove, name="Team Calendar")
	monkeypatch.setattr(dispatch_an_agent_py_module, "dispatch_an_agent", lambda **given: reply)
	synced = sync_daysteward_registerbooks_py_module.sync_all()
	assert synced == {
		"dispatched": True,
		"ok": False,
		"why": why,
		"alert": {"shown": True, "why": None},
	}
	assert grove["alerts"] == [
		{
			"title": "The sync did not finish",
			"body": f"{why} Ask for a RegisterBook sync to retry.",
			"opens": {"chat": "`@Sync DaySteward RegisterBooks Skill`"},
		}
	]


@pytest.mark.parametrize("raised", [RuntimeError("The dispatch timed out."), ValueError("No tier.")])
def test_a_dispatch_that_cannot_run_fires_an_alert(grove, monkeypatch, raised) -> None:
	_source(grove, name="Team Calendar")

	def _dispatch_an_agent(**given) -> dict:
		raise raised

	monkeypatch.setattr(dispatch_an_agent_py_module, "dispatch_an_agent", _dispatch_an_agent)
	synced = sync_daysteward_registerbooks_py_module.sync_all()
	assert (synced["ok"], synced["why"]) == (False, str(raised))
	assert [alert["body"] for alert in grove["alerts"]] == [f"{raised} Ask for a RegisterBook sync to retry."]


def test_a_long_reason_is_cut_to_what_an_alert_holds(grove, monkeypatch) -> None:
	_source(grove, name="Team Calendar")
	reply = {"ok": False, "text": "", "stderr": "x" * 900, "exit_code": 1}
	monkeypatch.setattr(dispatch_an_agent_py_module, "dispatch_an_agent", lambda **given: reply)
	assert len(sync_daysteward_registerbooks_py_module.sync_all()["why"]) == 200


def test_each_source_lists_with_its_sync_state(grove) -> None:
	_source(grove, name="Team Calendar")
	_source(grove, name="Town Pool", text="# Town Pool\n")
	listed = sync_daysteward_registerbooks_py_module.sources()
	assert [(source["name"], source["kind"], source["registerbook"]) for source in listed] == [
		("Team Calendar", "DaySteward Feed Source", "DaySteward Calendar"),
		("Town Pool", "DaySteward Feed Source", None),
	]
	assert listed[0]["sync_state"]["last_successful_read"] == "2026-11-10T15:00:00"
	assert listed[1]["sync_state"]["read_began"] is None


def test_a_record_that_cannot_be_read_still_lists(grove) -> None:
	_source(grove, name="Team Calendar")
	grove["records"].append(
		{"name": "Gone", "kind": "DaySteward Feed Source", "path": f"{py_bootstrap.CULTIVAR_INSTANCES}/DaySteward/Artifacts/Gone/Gone.mdai"}
	)
	assert [source["sync_state"] is None for source in sync_daysteward_registerbooks_py_module.sources()] == [False, True]


def test_an_unreadable_committed_source_keeps_its_name_and_leaves_the_others_readable(test_grove) -> None:
	folder = next(test_grove.rglob("DaySteward Feed Source.mdai")).parent / "Artifacts"
	broken = folder / "Town Pool/Town Pool.mdai"
	valid = folder / "Team Calendar/Team Calendar.mdai"
	artifact_history_py_module.save_changes(
		{broken.relative_to(test_grove).as_posix(): b"\xff", valid.relative_to(test_grove).as_posix(): _RECORD.encode()},
		message="Choose two sources",
	)
	broken.write_text(_RECORD.replace("Team Calendar", "Town Pool"), encoding="utf-8")
	listed = sync_daysteward_registerbooks_py_module.sources()
	assert [(item["name"], item["registerbook"]) for item in listed] == [
		("Team Calendar", "DaySteward Calendar"), ("Town Pool", None),
	]
	assert listed[1]["sync_state"] is None


def test_the_py_script_lists_and_dispatches_nothing(grove, capsys) -> None:
	_source(grove, name="Team Calendar")
	assert sync_daysteward_registerbooks_py_script.main(["--list"]) == 0
	printed = json.loads(capsys.readouterr().out)
	assert [source["name"] for source in printed["sources"]] == ["Team Calendar"]
	assert grove["dispatches"] == []


def test_the_py_script_exits_0_on_a_sync_and_on_a_grove_with_no_source(grove, capsys) -> None:
	assert sync_daysteward_registerbooks_py_script.main([]) == 0
	assert json.loads(capsys.readouterr().out)["dispatched"] is False
	_source(grove, name="Team Calendar")
	assert sync_daysteward_registerbooks_py_script.main([]) == 0
	assert json.loads(capsys.readouterr().out)["text"] == "Two sources read."


def test_the_py_script_exits_1_when_the_dispatch_fails(grove, monkeypatch, capsys) -> None:
	_source(grove, name="Team Calendar")
	reply = {"ok": False, "text": "", "stderr": "login expired", "exit_code": 1}
	monkeypatch.setattr(dispatch_an_agent_py_module, "dispatch_an_agent", lambda **given: reply)
	assert sync_daysteward_registerbooks_py_script.main([]) == 1
	assert json.loads(capsys.readouterr().out)["why"] == "login expired"

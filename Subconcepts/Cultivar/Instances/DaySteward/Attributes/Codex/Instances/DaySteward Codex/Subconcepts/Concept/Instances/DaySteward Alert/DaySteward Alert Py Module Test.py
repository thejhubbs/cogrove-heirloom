import json

import pytest

import coding_agent_harness_py_module
import coding_agent_harness_ide_extension_py_module as harness_extension
import daysteward_alert_py_module
import daysteward_alert_py_script
import operating_system_notification_py_module
import user_profile_py_module

_PROMPT = "`@Walk a DaySteward Brief Skill`\nNotes: a & b, \"c\" <d>"
_BRIEF = {
	"title": "Your Brief is ready",
	"body": "1 message stands out. 1 event waits for approval.",
	"opens": {"chat": _PROMPT},
}


@pytest.fixture(autouse=True)
def grove(tmp_path, monkeypatch):
	root = tmp_path / "Tea Shop"
	root.mkdir()
	monkeypatch.setattr(daysteward_alert_py_module, "_root", lambda: root)
	monkeypatch.setattr(user_profile_py_module, "works_in_ide", lambda: True)
	monkeypatch.setattr(
		harness_extension, "ide_chat_link", lambda prompt, *, preference: "ide://example/" + prompt.split()[0]
	)
	monkeypatch.setattr(
		coding_agent_harness_py_module, "terminal_chat_link", lambda prompt, *, preference: "term://example/"
	)
	return root


@pytest.fixture
def desktop(monkeypatch):
	def _desktop(answer: dict | None = None) -> list[dict]:
		sent: list[dict] = []

		def _show(notification: dict, *, app_name: str) -> dict:
			sent.append({**notification, "app_name": app_name})
			return answer or {"shown": True, "why": None}

		monkeypatch.setattr(operating_system_notification_py_module, "show_notification", _show)
		return sent

	return _desktop


def test_an_alert_is_returned_whole_with_each_text_trimmed() -> None:
	assert daysteward_alert_py_module.checked_alert({"title": "  Standup in 10 minutes "}) == {
		"title": "Standup in 10 minutes",
		"body": None,
		"opens": None,
	}
	alert = {
		"title": "Your Brief is ready",
		"body": " 1 event waits. ",
		"opens": {"chat": " Walk it. "},
	}
	assert daysteward_alert_py_module.checked_alert(alert) == {
		"title": "Your Brief is ready",
		"body": "1 event waits.",
		"opens": {"chat": "Walk it."},
	}
	assert daysteward_alert_py_module.checked_alert({"title": "x", "body": "  ", "opens": None})["body"] is None


def test_a_checked_alert_checks_the_same_again() -> None:
	checked = daysteward_alert_py_module.checked_alert(_BRIEF)
	assert daysteward_alert_py_module.checked_alert(checked) == checked


@pytest.mark.parametrize(
	"alert, said",
	[
		(["Your Brief is ready"], "An alert comes as an object"),
		({"title": "x", "link": {"file": "a"}}, "not `link`"),
		({"body": "x"}, "An alert needs a `title`"),
		({"title": "   "}, "`title` takes text"),
		({"title": 5}, "`title` takes text"),
		({"title": "x", "body": 5}, "`body` takes text"),
		({"title": "x", "opens": "Notes/My Brief.mdai"}, "`opens` takes one link"),
		({"title": "x", "opens": {"file": "a", "chat": "b"}}, "`opens` takes one link"),
		({"title": "x", "opens": {"web": "https://example.test"}}, "`opens` takes one link"),
		({"title": "x", "opens": {"file": "Notes/My Brief.mdai"}}, "`opens` takes one link"),
		({"title": "x", "opens": {"chat": "  "}}, "`opens` takes one link"),
		({"title": "x", "opens": {"chat": 5}}, "`opens` takes one link"),
		({"title": "x", "buttons": [{"label": "Review", "opens": {"chat": "b"}}]}, "not `buttons`"),
	],
)
def test_an_alert_out_of_shape_is_refused_and_nothing_shows(desktop, alert, said) -> None:
	sent = desktop()
	with pytest.raises(ValueError, match=said):
		daysteward_alert_py_module.checked_alert(alert)
	with pytest.raises(ValueError, match=said):
		daysteward_alert_py_module.fire_alert(alert)
	assert sent == []


def test_an_alert_is_a_notification_from_its_grove_whose_link_opens_ai_chat(desktop) -> None:
	sent = desktop()
	assert daysteward_alert_py_module.fire_alert(_BRIEF) == {"shown": True, "why": None}
	link = "ide://example/`@Walk"
	assert sent == [
		{
			"title": "Your Brief is ready",
			"body": "1 message stands out. 1 event waits for approval.",
			"opens": link,
			"app_name": "Tea Shop",
		}
	]


# A missing shortcut must never silently open another harness or disclose the prompt.
@pytest.mark.parametrize("unfilled", [True, False])
def test_an_alert_without_a_link_still_shows(desktop, monkeypatch, unfilled: bool) -> None:
	def _no_link(prompt, *, preference):
		assert (prompt, preference) == (_PROMPT, "Another Harness")
		if unfilled:
			raise coding_agent_harness_py_module.CodingAgentHarnessError("Unfilled preference")
		return None

	monkeypatch.setattr(harness_extension, "ide_chat_link", _no_link)
	sent = desktop()
	answer = daysteward_alert_py_module.fire_alert(_BRIEF, preference="Another Harness")
	assert answer["shown"]
	assert sent[0]["opens"] is None
	assert sent[0]["body"] == _BRIEF["body"]


def test_a_title_alone_is_a_notification_no_click_opens(desktop) -> None:
	sent = desktop()
	daysteward_alert_py_module.fire_alert({"title": "Standup in 10 minutes"})
	assert sent == [
		{"title": "Standup in 10 minutes", "body": None, "opens": None, "app_name": "Tea Shop"}
	]


def test_an_alert_the_machine_does_not_show_says_why(desktop) -> None:
	answer = {"shown": False, "why": "Ubuntu could not show the notification: no desktop session."}
	desktop(answer)
	assert daysteward_alert_py_module.fire_alert(_BRIEF) == answer


def test_where_the_user_does_not_work_in_the_ide_ai_chat_opens_in_a_terminal(desktop, monkeypatch) -> None:
	monkeypatch.setattr(user_profile_py_module, "works_in_ide", lambda: False)
	sent = desktop()
	daysteward_alert_py_module.fire_alert(_BRIEF)
	assert sent[0]["opens"] == "term://example/"


def test_the_py_script_fires_the_alert_it_is_given(desktop, capsys) -> None:
	sent = desktop()
	argv = [
		"--title",
		"Your Brief is ready",
		"--body",
		"1 event waits for approval.",
		"--opens",
		json.dumps({"chat": "Walk it."}),
	]
	assert daysteward_alert_py_script.main(argv) == 0
	assert json.loads(capsys.readouterr().out) == {"shown": True, "why": None}
	assert sent[0]["opens"] == "ide://example/Walk"


# An alert from the command line can direct its prompt to a particular harness.
def test_a_one_time_harness_preference_reaches_the_link(desktop, monkeypatch) -> None:
	sent = desktop()
	monkeypatch.setattr(
		harness_extension, "ide_chat_link", lambda prompt, *, preference: f"ide://{preference}/chat"
	)
	argv = ["--title", "Brief", "--opens", json.dumps({"chat": "Read it."}), "--preference", "Editor"]
	assert daysteward_alert_py_script.main(argv) == 0
	assert sent[0]["opens"] == "ide://Editor/chat"


def test_the_py_script_takes_a_title_alone(desktop, capsys) -> None:
	sent = desktop()
	assert daysteward_alert_py_script.main(["--title", "Standup in 10 minutes"]) == 0
	assert json.loads(capsys.readouterr().out)["shown"] is True
	assert (sent[0]["body"], sent[0]["opens"]) == (None, None)


def test_the_py_script_exits_0_where_no_alert_shows(desktop, capsys) -> None:
	desktop({"shown": False, "why": "Nobody is looking."})
	assert daysteward_alert_py_script.main(["--title", "Standup in 10 minutes"]) == 0
	assert json.loads(capsys.readouterr().out) == {"shown": False, "why": "Nobody is looking."}


def test_the_py_script_exits_1_on_an_alert_out_of_shape(desktop, capsys) -> None:
	sent = desktop()
	argv = ["--title", "x", "--opens", json.dumps({"web": "https://example.test"})]
	assert daysteward_alert_py_script.main(argv) == 1
	assert "`opens` takes one link" in json.loads(capsys.readouterr().out)["error"]
	assert sent == []

import json

import pytest

import coding_agent_harness_py_module
import daysteward_alert_py_module
import daysteward_alert_py_script
import operating_system_notification_py_module
import user_profile_py_module

_LINKS = {"terminal": "term://open?cwd=<grove>&q=<prompt>", "ide": "ide://harness/open?prompt=<prompt>"}
_PROMPT = "`@Walk a DaySteward Brief Skill`\nNotes: a & b, \"c\" <d>"
_QUOTED_PROMPT = "%60%40Walk%20a%20DaySteward%20Brief%20Skill%60%0ANotes%3A%20a%20%26%20b%2C%20%22c%22%20%3Cd%3E"
_REVIEW = {"label": "Review", "opens": {"chat": _PROMPT}}
_BRIEF = {
	"title": "Your Brief is ready",
	"body": "1 message stands out. 1 event waits for approval.",
	"opens": {"chat": _PROMPT},
	"buttons": [_REVIEW],
}


@pytest.fixture(autouse=True)
def grove(tmp_path, monkeypatch):
	root = tmp_path / "Tea Shop"
	root.mkdir()
	monkeypatch.setattr(daysteward_alert_py_module, "_root", lambda: root)
	monkeypatch.setattr(user_profile_py_module, "works_in_ide", lambda: True)
	monkeypatch.setattr(coding_agent_harness_py_module, "ai_chat_links", lambda: dict(_LINKS))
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
		"buttons": [],
	}
	alert = {
		"title": "Your Brief is ready",
		"body": " 1 event waits. ",
		"opens": {"chat": " Walk it. "},
		"buttons": [{"label": " Review ", "opens": {"chat": " Run it. "}}],
	}
	assert daysteward_alert_py_module.checked_alert(alert) == {
		"title": "Your Brief is ready",
		"body": "1 event waits.",
		"opens": {"chat": "Walk it."},
		"buttons": [{"label": "Review", "opens": {"chat": "Run it."}}],
	}
	assert daysteward_alert_py_module.checked_alert({"title": "x", "body": "  ", "opens": None, "buttons": None})["body"] is None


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
		({"title": "x", "buttons": _REVIEW}, "`buttons` takes a list"),
		({"title": "x", "buttons": [{"label": "Review"}]}, "Each button holds `label`, `opens`"),
		({"title": "x", "buttons": [{**_REVIEW, "style": "big"}]}, "Each button holds `label`, `opens`"),
		({"title": "x", "buttons": ["Review"]}, "Each button holds `label`, `opens`"),
		({"title": "x", "buttons": [{"label": " ", "opens": {"chat": "b"}}]}, "A button's `label` takes text"),
		({"title": "x", "buttons": [{"label": "Review", "opens": None}]}, "A button's `opens` takes one link"),
		({"title": "x", "buttons": [_REVIEW] * 6}, "at most 5 buttons, got 6"),
	],
)
def test_an_alert_out_of_shape_is_refused_and_nothing_shows(desktop, alert, said) -> None:
	sent = desktop()
	with pytest.raises(ValueError, match=said):
		daysteward_alert_py_module.checked_alert(alert)
	with pytest.raises(ValueError, match=said):
		daysteward_alert_py_module.fire_alert(alert)
	assert sent == []


def test_five_buttons_fit(desktop) -> None:
	sent = desktop()
	assert daysteward_alert_py_module.fire_alert({"title": "x", "buttons": [_REVIEW] * 5})["shown"] is True
	assert len(sent[0]["buttons"]) == 5


def test_an_alert_is_a_notification_from_its_grove_whose_links_open_ai_chat(desktop) -> None:
	sent = desktop()
	assert daysteward_alert_py_module.fire_alert(_BRIEF) == {"shown": True, "why": None}
	link = f"ide://harness/open?prompt={_QUOTED_PROMPT}"
	assert sent == [
		{
			"title": "Your Brief is ready",
			"body": "1 message stands out. 1 event waits for approval.",
			"opens": link,
			"buttons": [{"label": "Review", "opens": link}],
			"app_name": "Tea Shop",
		}
	]


def test_a_title_alone_is_a_notification_no_click_opens(desktop) -> None:
	sent = desktop()
	daysteward_alert_py_module.fire_alert({"title": "Standup in 10 minutes"})
	assert sent == [
		{"title": "Standup in 10 minutes", "body": None, "opens": None, "buttons": [], "app_name": "Tea Shop"}
	]


def test_an_alert_the_machine_does_not_show_says_why(desktop) -> None:
	answer = {"shown": False, "why": "`@Ubuntu OS` has no way to show a notification."}
	desktop(answer)
	assert daysteward_alert_py_module.fire_alert(_BRIEF) == answer


def test_where_the_user_does_not_work_in_the_ide_ai_chat_opens_in_a_terminal(desktop, grove, monkeypatch) -> None:
	monkeypatch.setattr(user_profile_py_module, "works_in_ide", lambda: False)
	sent = desktop()
	daysteward_alert_py_module.fire_alert({**_BRIEF, "opens": None})
	assert sent[0]["opens"] is None
	quoted_root = str(grove).replace("/", "%2F").replace(" ", "%20")
	assert [button["opens"] for button in sent[0]["buttons"]] == [f"term://open?cwd={quoted_root}&q={_QUOTED_PROMPT}"]


def test_the_py_script_fires_the_alert_it_is_given(desktop, capsys) -> None:
	sent = desktop()
	argv = [
		"--title",
		"Your Brief is ready",
		"--body",
		"1 event waits for approval.",
		"--opens",
		json.dumps({"chat": "Walk it."}),
		"--buttons",
		json.dumps([_REVIEW]),
	]
	assert daysteward_alert_py_script.main(argv) == 0
	assert json.loads(capsys.readouterr().out) == {"shown": True, "why": None}
	assert sent[0]["opens"] == "ide://harness/open?prompt=Walk%20it."
	assert [button["label"] for button in sent[0]["buttons"]] == ["Review"]


def test_the_py_script_takes_a_title_alone(desktop, capsys) -> None:
	sent = desktop()
	assert daysteward_alert_py_script.main(["--title", "Standup in 10 minutes"]) == 0
	assert json.loads(capsys.readouterr().out)["shown"] is True
	assert (sent[0]["body"], sent[0]["opens"], sent[0]["buttons"]) == (None, None, [])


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

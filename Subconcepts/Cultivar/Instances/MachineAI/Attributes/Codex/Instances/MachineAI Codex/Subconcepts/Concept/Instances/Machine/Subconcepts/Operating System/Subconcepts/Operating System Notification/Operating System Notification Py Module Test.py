import base64
import json
import subprocess
import xml.etree.ElementTree as ElementTree

import pytest

import operating_system_notification_py_module
import operating_system_py_module

_KETTLE = {
	"title": "The kettle is on",
	"body": "Tea in 4 minutes.",
	"opens": "https://tea.test/kettle",
	"buttons": [{"label": "Stop it", "opens": "tea://stop?why=too+hot&now=1"}],
}
_TITLE_ALONE = {"title": "The kettle is on", "body": None, "opens": None, "buttons": []}


@pytest.fixture(autouse=True)
def on_wsl(monkeypatch):
	monkeypatch.setattr(operating_system_py_module, "this_system", lambda: "WSL OS")


@pytest.fixture
def windows(monkeypatch):
	def _windows(answer: bytes = b"Enabled\r\n", *, exit_code: int = 0, raises: Exception | None = None) -> list[dict]:
		sent: list[dict] = []

		def _run(payload: str) -> subprocess.CompletedProcess:
			sent.append(json.loads(base64.b64decode(payload)))
			if raises is not None:
				raise raises
			return subprocess.CompletedProcess(args=[], returncode=exit_code, stdout=answer, stderr=b"")

		monkeypatch.setattr(operating_system_notification_py_module, "_run_powershell", _run)
		return sent

	return _windows


def _show(notification: dict) -> dict:
	return operating_system_notification_py_module.show_notification(notification, app_name="Tea Shop")


def _toast(sent: list[dict]) -> ElementTree.Element:
	assert len(sent) == 1
	return ElementTree.fromstring(sent[0]["xml"])


def test_a_notification_shows_as_a_toast_whose_links_windows_opens(windows) -> None:
	sent = windows()
	assert _show(_KETTLE) == {"shown": True, "why": None}
	toast = _toast(sent)
	assert toast.attrib == {"activationType": "protocol", "launch": "https://tea.test/kettle", "duration": "long"}
	assert toast.find("visual/binding").attrib == {"template": "ToastGeneric"}
	assert [text.text for text in toast.findall("visual/binding/text")] == ["The kettle is on", "Tea in 4 minutes."]
	assert [action.attrib for action in toast.findall("actions/action")] == [
		{"content": "Stop it", "activationType": "protocol", "arguments": "tea://stop?why=too+hot&now=1"}
	]


def test_a_toast_carries_the_name_of_its_app(windows) -> None:
	sent = windows()
	_show(_TITLE_ALONE)
	assert (sent[0]["id"], sent[0]["name"]) == ("CoGrove.TeaShop", "Tea Shop")


def test_a_title_alone_is_a_toast_no_click_opens(windows) -> None:
	sent = windows()
	assert _show(_TITLE_ALONE) == {"shown": True, "why": None}
	toast = _toast(sent)
	assert toast.attrib == {"duration": "long"}
	assert [text.text for text in toast.findall("visual/binding/text")] == ["The kettle is on"]
	assert toast.find("actions") is None


def test_a_toast_holds_as_many_buttons_as_a_notification_can(windows) -> None:
	sent = windows()
	limit = operating_system_notification_py_module.BUTTON_LIMIT
	_show({**_KETTLE, "buttons": _KETTLE["buttons"] * limit})
	assert len(_toast(sent).findall("actions/action")) == limit


def test_text_from_anywhere_is_written_as_text(windows) -> None:
	sent = windows()
	body = "Line one\nLine two é ✓ </text><action/>"
	_show(
		{
			"title": "<b>Tom & \"Jerry's\"</b> \x07rang\x00",
			"body": body,
			"opens": None,
			"buttons": [{"label": "Say \"hi\" & <go>", "opens": "tea://say?a=1&b=\"2\""}],
		}
	)
	toast = _toast(sent)
	assert [text.text for text in toast.findall("visual/binding/text")] == ["<b>Tom & \"Jerry's\"</b> rang", body]
	assert toast.find("actions/action").attrib["content"] == "Say \"hi\" & <go>"
	assert toast.find("actions/action").attrib["arguments"] == "tea://say?a=1&b=\"2\""


def test_a_system_with_no_way_to_show_one_shows_nothing_and_says_so(windows, monkeypatch) -> None:
	monkeypatch.setattr(operating_system_py_module, "this_system", lambda: "Ubuntu OS")
	sent = windows()
	assert _show(_KETTLE) == {"shown": False, "why": "`@Ubuntu OS` has no way to show a notification."}
	assert sent == []


def test_windows_holding_the_apps_notifications_off_is_not_shown(windows) -> None:
	windows(b"DisabledForUser\r\n")
	assert _show(_KETTLE) == {"shown": False, "why": "Windows holds notifications from Tea Shop off: DisabledForUser."}


def test_a_toast_windows_refuses_is_not_shown_and_says_why(windows) -> None:
	windows(b"Exception calling \"LoadXml\":\r\n  bad toast\r\n", exit_code=1)
	assert _show(_KETTLE) == {
		"shown": False,
		"why": 'Windows could not show the notification: Exception calling "LoadXml": bad toast.',
	}


@pytest.mark.parametrize(
	"raised",
	[FileNotFoundError(2, "No such file or directory"), subprocess.TimeoutExpired(cmd="powershell.exe", timeout=30)],
)
def test_windows_out_of_reach_is_not_shown_and_raises_nothing(windows, raised) -> None:
	windows(raises=raised)
	shown = _show(_KETTLE)
	assert shown["shown"] is False
	assert shown["why"].startswith("Windows could not be reached to show the notification: ")


def test_powershell_is_started_by_its_full_path_with_no_window_and_fed_the_toast(monkeypatch) -> None:
	seen: dict = {}

	def _run(command_line: list[str], **options) -> subprocess.CompletedProcess:
		seen["command_line"] = command_line
		seen["options"] = options
		return subprocess.CompletedProcess(args=command_line, returncode=0, stdout=b"Enabled\r\n", stderr=b"")

	monkeypatch.setattr(subprocess, "run", _run)
	assert operating_system_notification_py_module._run_powershell("c2VudA==").stdout == b"Enabled\r\n"
	assert seen["command_line"][:6] == [
		"/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe",
		"-NoProfile",
		"-NonInteractive",
		"-WindowStyle",
		"Hidden",
		"-EncodedCommand",
	]
	script = base64.b64decode(seen["command_line"][6]).decode("utf-16-le")
	assert "HKCU:\\SOFTWARE\\Classes\\AppUserModelId\\" in script
	assert "CreateToastNotifier($toast.id)" in script
	assert seen["options"]["input"] == b"c2VudA==\n"
	assert (seen["options"]["timeout"], seen["options"]["capture_output"]) == (30, True)

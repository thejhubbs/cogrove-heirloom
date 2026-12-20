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
	"opens": "tea://kettle?why=too+hot&now=1",
}
_TITLE_ALONE = {"title": "The kettle is on", "body": None, "opens": None}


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


def test_a_notification_shows_as_a_toast_whose_link_windows_opens(windows) -> None:
	sent = windows()
	assert _show(_KETTLE) == {"shown": True, "why": None}
	toast = _toast(sent)
	assert toast.attrib == {"activationType": "protocol", "launch": "tea://kettle?why=too+hot&now=1", "duration": "long"}
	assert toast.find("visual/binding").attrib == {"template": "ToastGeneric"}
	assert [text.text for text in toast.findall("visual/binding/text")] == ["The kettle is on", "Tea in 4 minutes."]
	assert toast.find("actions") is None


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


def test_text_from_anywhere_is_written_as_text(windows) -> None:
	sent = windows()
	body = "Line one\nLine two é ✓ </text><action/>"
	_show(
		{
			"title": "<b>Tom & \"Jerry's\"</b> \x07rang\x00",
			"body": body,
			"opens": "tea://say?a=1&b=\"2\"",
		}
	)
	toast = _toast(sent)
	assert [text.text for text in toast.findall("visual/binding/text")] == ["<b>Tom & \"Jerry's\"</b> rang", body]
	assert toast.attrib["launch"] == "tea://say?a=1&b=\"2\""


@pytest.fixture
def mac(monkeypatch):
	monkeypatch.setattr(operating_system_py_module, "this_system", lambda: "Mac OS")

	def _mac(*, exit_code: int = 0, stderr: str = "", raises: Exception | None = None) -> list[list[str]]:
		sent: list[list[str]] = []

		def _run(arguments: list[str]) -> subprocess.CompletedProcess:
			sent.append(arguments)
			if raises is not None:
				raise raises
			return subprocess.CompletedProcess(args=[], returncode=exit_code, stdout="", stderr=stderr)

		monkeypatch.setattr(operating_system_notification_py_module, "_run_terminal_notifier", _run)
		return sent

	return _mac


def test_on_a_mac_a_notification_shows_as_a_banner_whose_link_macos_opens(mac) -> None:
	sent = mac()
	assert _show(_KETTLE) == {"shown": True, "why": None}
	assert sent == [
		[
			"-title", "\\The kettle is on",
			"-subtitle", "\\Tea Shop",
			"-message", "\\Tea in 4 minutes.",
			"-open", "tea://kettle?why=too+hot&now=1",
		]
	]


def test_on_a_mac_a_title_alone_names_its_app_as_the_body_and_no_click_opens(mac) -> None:
	sent = mac()
	assert _show(_TITLE_ALONE) == {"shown": True, "why": None}
	assert sent == [["-title", "\\The kettle is on", "-message", "\\Tea Shop"]]


def test_on_a_mac_text_that_begins_like_an_option_or_a_list_is_shown_as_text(mac) -> None:
	sent = mac()
	_show({"title": "[Tea] is ready", "body": "-o milk", "opens": None})
	assert sent[0] == ["-title", "\\[Tea] is ready", "-subtitle", "\\Tea Shop", "-message", "\\-o milk"]


def test_on_a_mac_notifications_held_off_are_not_shown_and_say_why(mac) -> None:
	mac(exit_code=3, stderr="Notifications are turned off for this application.\nEnable them in System Settings > Notifications.\n")
	assert _show(_KETTLE) == {
		"shown": False,
		"why": (
			"`terminal-notifier` did not show the notification: Notifications are turned off for this "
			"application. Enable them in System Settings > Notifications."
		),
	}


def test_a_mac_without_the_notifier_needs_the_command(mac) -> None:
	mac(raises=FileNotFoundError(2, "No such file or directory"))
	shown = _show(_KETTLE)
	assert shown["shown"] is False
	assert "brew install terminal-notifier" in shown["why"]
	assert "System Settings" not in shown["why"]


def test_a_timeout_does_not_ask_for_another_install(mac) -> None:
	mac(raises=subprocess.TimeoutExpired(cmd="terminal-notifier", timeout=30))
	shown = _show(_KETTLE)
	assert shown["shown"] is False
	assert shown["why"].startswith("`terminal-notifier` does not run here: ")


def test_terminal_notifier_is_started_by_its_name_and_given_each_argument(monkeypatch) -> None:
	seen: dict = {}

	def _run(command_line: list[str], **options) -> subprocess.CompletedProcess:
		seen["command_line"] = command_line
		seen["options"] = options
		return subprocess.CompletedProcess(args=command_line, returncode=0, stdout="", stderr="")

	monkeypatch.setattr(subprocess, "run", _run)
	assert operating_system_notification_py_module._run_terminal_notifier(["-message", "\\Tea"]).returncode == 0
	assert seen["command_line"] == ["terminal-notifier", "-message", "\\Tea"]
	assert (seen["options"]["timeout"], seen["options"]["capture_output"]) == (30, True)


def test_a_missing_way_reports_the_gap_without_claiming_an_attempt(windows, monkeypatch) -> None:
	monkeypatch.setitem(operating_system_notification_py_module._WAYS, "WSL OS", None)
	sent = windows()
	assert _show(_KETTLE) == {"shown": False, "why": "`@WSL OS` has no way to show a notification."}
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

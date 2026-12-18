import base64
import html
import json
import re
import subprocess
from pathlib import Path

import operating_system_py_module

# The most buttons a Windows toast shows, and so the most every notification holds.
BUTTON_LIMIT = 5
# What XML 1.0 holds no character for.
_UNWRITABLE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
# A job cron starts has no Windows folder on its `PATH`, so the full path.
_POWERSHELL = Path("/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe")
_TIMEOUT_SECONDS = 30
_ENABLED = "Enabled"
# Reads the toast from its input as base64, so no character of it meets a
# `@Command - Line` or the console's code page. The key it writes is what gives a
# toast its app name. Its one line of output is the notifier's setting, or why
# it failed.
_TOAST_POWERSHELL = r"""
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
try {
	$sent = [Console]::In.ReadLine()
	$toast = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($sent)) | ConvertFrom-Json
	$key = 'HKCU:\SOFTWARE\Classes\AppUserModelId\' + $toast.id
	if (-not (Test-Path $key)) { New-Item -Path $key -Force | Out-Null }
	Set-ItemProperty -Path $key -Name DisplayName -Value $toast.name
	[void][Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime]
	[void][Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime]
	$xml = New-Object Windows.Data.Xml.Dom.XmlDocument
	$xml.LoadXml($toast.xml)
	$notifier = [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($toast.id)
	$notifier.Show((New-Object Windows.UI.Notifications.ToastNotification $xml))
	Write-Output $notifier.Setting
} catch {
	Write-Output $_.Exception.Message
	exit 1
}
"""


def _xml(text: str) -> str:
	return html.escape(_UNWRITABLE.sub("", text), quote=True)


def _toast_xml(notification: dict) -> str:
	# Each link is opened by Windows itself, so a click still opens it once the
	# process that showed the toast has exited.
	opening = '<toast duration="long">'
	if notification["opens"] is not None:
		opening = f'<toast activationType="protocol" launch="{_xml(notification["opens"])}" duration="long">'
	texts = "".join(
		f"<text>{_xml(text)}</text>" for text in (notification["title"], notification["body"]) if text is not None
	)
	actions = "".join(
		f'<action content="{_xml(button["label"])}" activationType="protocol" arguments="{_xml(button["opens"])}" />'
		for button in notification["buttons"]
	)
	return (
		f'{opening}<visual><binding template="ToastGeneric">{texts}</binding></visual>'
		+ (f"<actions>{actions}</actions>" if actions else "")
		+ "</toast>"
	)


def _app_id(app_name: str) -> str:
	# An app id holds no space.
	return "CoGrove." + "".join(ch for ch in app_name if ch.isalnum())


def _run_powershell(sent: str) -> subprocess.CompletedProcess:
	encoded = base64.b64encode(_TOAST_POWERSHELL.encode("utf-16-le")).decode("ascii")
	return subprocess.run(
		[str(_POWERSHELL), "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-EncodedCommand", encoded],
		input=(sent + "\n").encode("ascii"),
		capture_output=True,
		timeout=_TIMEOUT_SECONDS,
		cwd=_POWERSHELL.parent,
		check=False,
	)


def _windows_toast(notification: dict, *, app_name: str) -> None:
	toast = {"id": _app_id(app_name), "name": app_name, "xml": _toast_xml(notification)}
	sent = base64.b64encode(json.dumps(toast).encode("utf-8")).decode("ascii")
	try:
		done = _run_powershell(sent)
	except (OSError, subprocess.SubprocessError) as exc:
		raise operating_system_py_module.OperatingSystemError(f"Windows could not be reached to show the notification: {exc}") from exc
	said = " ".join(done.stdout.decode("utf-8", errors="replace").split())
	if done.returncode != 0:
		raise operating_system_py_module.OperatingSystemError(f"Windows could not show the notification: {said or 'it gave no reason'}")
	if said != _ENABLED:
		raise operating_system_py_module.OperatingSystemError(f"Windows holds notifications from {app_name} off: {said or 'unknown'}")


_WAYS = {
	"Unix OS": None,
	"Ubuntu OS": None,
	"WSL OS": _windows_toast,
	"Mac OS": None,
	"Windows OS": None,
}


def show_notification(notification: dict, *, app_name: str) -> dict:
	# A notification that does not show stops nothing, so whoever asked is told why
	# and goes on.
	try:
		show = operating_system_py_module.way_here(_WAYS, job="show a notification")
		show(notification, app_name=app_name)
	except operating_system_py_module.OperatingSystemError as exc:
		return {"shown": False, "why": f"{exc}."}
	return {"shown": True, "why": None}

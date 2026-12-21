import base64
import hashlib
import html
import json
import os
import re
import shlex
import subprocess
from pathlib import Path

import operating_system_py_module

# What XML 1.0 holds no character for.
_UNWRITABLE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
# A job cron starts has no Windows folder on its `PATH`, so the full path.
_POWERSHELL = Path("/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe")
_TIMEOUT_SECONDS = 30
_TERMINAL_NOTIFIER = "terminal-notifier"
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
	# The link is opened by Windows itself, so a click still opens it once the
	# process that showed the toast has exited.
	opening = '<toast duration="long">'
	if notification["opens"] is not None:
		opening = f'<toast activationType="protocol" launch="{_xml(notification["opens"])}" duration="long">'
	texts = "".join(
		f"<text>{_xml(text)}</text>" for text in (notification["title"], notification["body"]) if text is not None
	)
	return f'{opening}<visual><binding template="ToastGeneric">{texts}</binding></visual></toast>'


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


def _typed(text: str) -> str:
	# terminal-notifier takes one backslash off the front of each value, and
	# misreads a value that begins with a bracket, a quote or a dash without one.
	return "\\" + text


def _run_terminal_notifier(arguments: list[str]) -> subprocess.CompletedProcess:
	return subprocess.run(
		[_TERMINAL_NOTIFIER, *arguments], capture_output=True, text=True, timeout=_TIMEOUT_SECONDS, check=False
	)


def _mac_banner(notification: dict, *, app_name: str) -> None:
	# macOS names terminal-notifier as the sender of each banner, so the app name
	# is a line of the banner itself: under the title, or as the body where
	# there is none. macOS opens the link, since terminal-notifier exits at once.
	arguments = ["-title", _typed(notification["title"])]
	if notification["body"] is None:
		arguments += ["-message", _typed(app_name)]
	else:
		arguments += ["-subtitle", _typed(app_name), "-message", _typed(notification["body"])]
	if notification["opens"] is not None:
		arguments += ["-open", notification["opens"]]
	try:
		done = _run_terminal_notifier(arguments)
	except FileNotFoundError as exc:
		raise operating_system_py_module.OperatingSystemError(
			f"`{_TERMINAL_NOTIFIER}` is missing. Run `brew install {_TERMINAL_NOTIFIER}` and check PATH"
		) from exc
	except (OSError, subprocess.SubprocessError) as exc:
		raise operating_system_py_module.OperatingSystemError(f"`{_TERMINAL_NOTIFIER}` does not run here: {exc}") from exc
	if done.returncode != 0:
		# Where macOS holds its notifications off, terminal-notifier says so, and how to turn them on.
		said = " ".join((done.stderr or done.stdout).split())
		raise operating_system_py_module.OperatingSystemError(
			f"`{_TERMINAL_NOTIFIER}` did not show the notification: {said.rstrip('.') or 'it gave no reason'}"
		)


# A click can come long after the sender exits. D-Bus starts this action on
# demand. GNOME holds the URL with the notification, never in the launcher.
_OPEN_LINK = """
import sys
from gi.repository import Gio, GLib

app = Gio.Application(application_id=sys.argv[1], flags=Gio.ApplicationFlags.IS_SERVICE)
action = Gio.SimpleAction.new("open", GLib.VariantType.new("s"))
action.connect("activate", lambda action, target: Gio.AppInfo.launch_default_for_uri(target.get_string(), None))
app.add_action(action)
app.run([sys.argv[0]])
"""

# Ubuntu ships Gio for its own Python, outside the virtual environment.
# Ask GNOME directly so a refused notification comes back with its reason.
_LINKED_BANNER = """
import json
import sys
import time
from pathlib import Path

try:
	from gi.repository import Gio, GLib
except ImportError:
	sys.exit("Install python3-gi for Ubuntu's system Python to show a link")

try:
	from gi.repository.GioUnix import DesktopAppInfo
except ImportError:
	from gi.repository.Gio import DesktopAppInfo

def register(path, group, entries):
	keyfile = GLib.KeyFile()
	for key, value in entries.items():
		keyfile.set_string(group, key, value)
	contents = keyfile.to_data()[0].encode()
	if path.is_file() and path.read_bytes() == contents:
		return False
	path.parent.mkdir(parents=True, exist_ok=True)
	GLib.file_set_contents(str(path), contents)
	return True

desktop, service, banner = json.load(sys.stdin)
app_id = service["Name"]
try:
	bus = Gio.bus_get_sync(Gio.BusType.SESSION)
	daemon = ("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus")
	api = "org.gtk.Notifications"
	if not bus.call_sync(*daemon, "NameHasOwner", GLib.Variant("(s)", (api,)), None, 0, -1).unpack()[0]:
		sys.exit("No GNOME notification service in this desktop session")
	scheme = GLib.uri_parse_scheme(banner["default-action-target"])
	if not scheme or not Gio.AppInfo.get_default_for_uri_scheme(scheme):
		sys.exit("No application is registered to open this link")
	data = Path(GLib.get_user_data_dir())
	entry = data / "applications" / (app_id + ".desktop")
	register(entry, "Desktop Entry", desktop)
	try:
		info = DesktopAppInfo.new_from_filename(str(entry))
	except TypeError:
		info = None
	if not info or not info.get_executable():
		sys.exit("GNOME cannot find the notification launcher. Check gapplication from libglib2.0-bin")
	if register(data / "dbus-1/services" / (app_id + ".service"), "D-BUS Service", service):
		bus.call_sync(*daemon, "ReloadConfig", None, None, 0, -1)

	fields = {key: GLib.Variant("s", value) for key, value in banner.items()}
	args = GLib.Variant("(ssa{sv})", (app_id, GLib.uuid_string_random(), fields))
	# GNOME Shell waits five seconds to refresh its app list. Until it finds
	# a new desktop entry, InvalidApp means it accepted no banner.
	deadline = time.monotonic() + 10
	while True:
		try:
			bus.call_sync(api, "/org/gtk/Notifications", api, "AddNotification", args, None, 0, -1)
			break
		except GLib.Error as error:
			if Gio.DBusError.get_remote_error(error) != "org.gtk.Notifications.Error.InvalidApp" or time.monotonic() >= deadline:
				raise
			time.sleep(0.5)
except (GLib.Error, OSError) as error:
	sys.exit(str(error))
"""


def _ubuntu_session() -> dict[str, str]:
	# A scheduled job can lack the desktop's environment even while the user is signed in.
	env = os.environ.copy()
	if "DBUS_SESSION_BUS_ADDRESS" not in env:
		bus = Path(env.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}") / "bus"
		if bus.is_socket():
			env["DBUS_SESSION_BUS_ADDRESS"] = f"unix:path={bus}"
	return env


def _ubuntu_banner(notification: dict, *, app_name: str) -> None:
	title = _UNWRITABLE.sub("", notification["title"])
	body = _UNWRITABLE.sub("", notification["body"] or "")
	url = notification["opens"]
	payload = None
	if url is None:
		# notify-send accepts markup in the body. An action would make it wait for the click.
		command = ["notify-send", "--app-name=" + app_name, "--", title]
		if body:
			command.append(html.escape(body, quote=False))
	else:
		# A D-Bus name has a restricted alphabet. Keep the display name intact.
		app_id = "org.cogrove.Alerts.G" + hashlib.sha256(app_name.encode()).hexdigest()[:16]
		# Even with D-Bus activation, GNOME reads the executable to prepare
		# a launch. A desktop entry without Exec can crash the whole session.
		desktop = {
			"Type": "Application", "Name": app_name, "NoDisplay": "true",
			"DBusActivatable": "true", "X-GNOME-UsesNotifications": "true",
			"Exec": f"/usr/bin/gapplication launch {app_id}",
		}
		service = {"Name": app_id, "Exec": shlex.join(["/usr/bin/python3", "-I", "-c", _OPEN_LINK, app_id])}
		banner = {"title": title, "default-action": "app.open", "default-action-target": url}
		if body:
			banner["body"] = body
		payload = json.dumps([desktop, service, banner])
		command = ["/usr/bin/python3", "-I", "-c", _LINKED_BANNER]
	try:
		done = subprocess.run(
			command, input=payload, env=_ubuntu_session(), capture_output=True, text=True,
			errors="replace", timeout=_TIMEOUT_SECONDS, check=False,
		)
	except FileNotFoundError as exc:
		package = "libnotify-bin" if url is None else "python3"
		raise operating_system_py_module.OperatingSystemError(f"`{command[0]}` is missing. Install {package}") from exc
	except subprocess.TimeoutExpired as exc:
		raise operating_system_py_module.OperatingSystemError(f"Ubuntu did not answer within {_TIMEOUT_SECONDS} seconds") from exc
	except OSError as exc:
		raise operating_system_py_module.OperatingSystemError(f"Could not run {command[0]}: {exc}") from exc
	if done.returncode:
		said = " ".join((done.stderr or done.stdout).split())
		raise operating_system_py_module.OperatingSystemError(
			f"Ubuntu could not show the notification: {said.rstrip('.') or f'exit {done.returncode}'}"
		)


_WAYS = {
	"Unix OS": None,
	"Ubuntu OS": _ubuntu_banner,
	"WSL OS": _windows_toast,
	"Mac OS": _mac_banner,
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

import os
import plistlib
import re
import shutil
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

import pytest

import operating_system_py_module
import operating_system_service_py_module
import orchard_py_module


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# Robin keeps an `@Orchard` on an Ubuntu `@Machine`: the `@Heirloom`, and two `@Grove`s,
# Guest Book and Sandbox. A `@Grove` there can have a Tea Kettle, a program of its own
# that is kept running, and each Tea Kettle is a service of one kind. Robin's `@Agent`
# has put the files of that kind in place.
#
# Robin later opens the same `@Orchard` on a Mac, where launchd keeps each service as
# a LaunchAgent of Robin's own, and Homebrew installed the teapot.
#
# The `@Machine` is plain folders under a temporary one. No test runs `systemctl`
# or `launchctl`: Staging, at the foot of this file, says what each
# `@Command - Run` answers.


# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------

# Guest Book is given a Tea Kettle. Its words land in the `@Grove`, it is listed
# for the next start of the `@Machine`, and it is started with no password asked.
def test_a_new_service_is_started(machine: _Machine) -> None:
	assert machine.sync({"Guest Book": ["boil", "--cup", "Robin's Cup"]}) == {
		"written": [_GUEST_BOOK],
		"removed": [],
		"started": [_GUEST_BOOK],
		"restarted": [],
		"failed": {},
	}
	assert (machine.grove("Guest Book") / ".cache/tea-kettle").read_text(encoding="utf-8") == "boil\n--cup\nRobin's Cup\n"
	assert machine.listed() == "Subconcepts-Grove-Instances-Guest\\x20Book\n"
	assert machine.ran == [["systemctl", "--no-ask-password", "start", _GUEST_BOOK]]


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

# sync_services
#
# The `@Agent` brings each Tea Kettle in line...


# ...and with nothing changed, nothing is run, so a Tea Kettle Robin stopped
# stays stopped.
def test_a_service_that_did_not_change_is_left_alone(machine: _Machine) -> None:
	machine.sync({"Guest Book": ["boil"]})
	done = len(machine.ran)
	assert machine.sync({"Guest Book": ["boil"]}) == {"written": [], "removed": [], "started": [], "restarted": [], "failed": {}}
	assert machine.ran[done:] == []


# ...and the one whose words changed is restarted, alone.
def test_a_service_that_changed_is_restarted(machine: _Machine) -> None:
	machine.sync({"Guest Book": ["boil"], "Sandbox": ["boil"]})
	done = len(machine.ran)
	changed = machine.sync({"Guest Book": ["simmer"], "Sandbox": ["boil"]})
	assert (changed["written"], changed["started"], changed["restarted"]) == ([_GUEST_BOOK], [], [_GUEST_BOOK])
	assert machine.ran[done:] == [["systemctl", "--no-ask-password", "restart", _GUEST_BOOK]]


# ...and the one that is no longer wanted is stopped, and leaves the list.
def test_a_service_no_longer_wanted_is_stopped(machine: _Machine) -> None:
	machine.sync({"Guest Book": ["boil"], "Sandbox": ["boil"]})
	assert machine.listed() == "Subconcepts-Grove-Instances-Guest\\x20Book\nSubconcepts-Grove-Instances-Sandbox\n"
	done = len(machine.ran)
	assert machine.sync({"Guest Book": ["boil"]})["removed"] == [_SANDBOX]
	assert machine.ran[done:] == [["systemctl", "--no-ask-password", "stop", _SANDBOX]]
	assert machine.listed() == "Subconcepts-Grove-Instances-Guest\\x20Book\n"


# ...and with none wanted at all, the list is left empty.
def test_an_orchard_that_runs_none_leaves_an_empty_list(machine: _Machine) -> None:
	machine.sync({"Guest Book": ["boil"]})
	machine.sync({})
	assert machine.listed() == ""


# ...But systemd will not start Guest Book's. The report says why, and Sandbox's is
# started all the same.
def test_one_service_that_fails_holds_no_other_back(machine: _Machine) -> None:
	machine.refused = {_GUEST_BOOK: "Unit is masked."}
	done = machine.sync({"Guest Book": ["boil"], "Sandbox": ["boil"]})
	assert done["started"] == [_SANDBOX]
	assert done["failed"] == {_GUEST_BOOK: f"systemd did not start {_GUEST_BOOK}: Unit is masked."}


# ...and Guest Book's is still wanted, so it stays on the list that starts each one with
# the `@Machine`, and each sync tries it again until it runs. Robin stops it after that,
# and it stays stopped.
def test_a_start_that_failed_is_tried_again_until_it_runs(machine: _Machine) -> None:
	machine.refused = {_GUEST_BOOK: "Unit is masked."}
	for _ in range(2):
		assert list(machine.sync({"Guest Book": ["boil"]})["failed"]) == [_GUEST_BOOK]
		assert machine.listed() == "Subconcepts-Grove-Instances-Guest\\x20Book\n"
	machine.refused = {}
	done = len(machine.ran)
	again = machine.sync({"Guest Book": ["boil"]})
	assert (again["restarted"], again["failed"]) == ([_GUEST_BOOK], {})
	assert machine.ran[done:] == [["systemctl", "--no-ask-password", "restart", _GUEST_BOOK]]
	done = len(machine.ran)
	machine.sync({"Guest Book": ["boil"]})
	assert machine.ran[done:] == []


# ...But systemd will not restart Guest Book's on its new words. They are in the `@Grove`
# by then, and the next sync still knows that the Tea Kettle runs on the old ones.
def test_a_restart_that_failed_is_tried_again(machine: _Machine) -> None:
	machine.sync({"Guest Book": ["boil"]})
	machine.refused = {_GUEST_BOOK: "Access denied"}
	assert list(machine.sync({"Guest Book": ["simmer"]})["failed"]) == [_GUEST_BOOK]
	machine.refused = {}
	done = len(machine.ran)
	again = machine.sync({"Guest Book": ["simmer"]})
	assert (again["written"], again["restarted"], again["failed"]) == ([], [_GUEST_BOOK], {})
	assert machine.ran[done:] == [["systemctl", "--no-ask-password", "restart", _GUEST_BOOK]]
	done = len(machine.ran)
	machine.sync({"Guest Book": ["simmer"]})
	assert machine.ran[done:] == []


# ...But systemd will not stop Sandbox's, which is no longer wanted. It leaves the list, so
# it does not start with the `@Machine`, and the next sync tries to stop it again.
def test_a_stop_that_failed_is_tried_again(machine: _Machine) -> None:
	machine.sync({"Sandbox": ["boil"]})
	machine.refused = {_SANDBOX: "Access denied"}
	assert list(machine.sync({})["failed"]) == [_SANDBOX]
	assert machine.listed() == ""
	machine.refused = {}
	done = len(machine.ran)
	again = machine.sync({})
	assert (again["removed"], again["failed"]) == ([_SANDBOX], {})
	assert machine.ran[done:] == [["systemctl", "--no-ask-password", "stop", _SANDBOX]]
	done = len(machine.ran)
	machine.sync({})
	assert machine.ran[done:] == []


# ...and where Sandbox wants its Tea Kettle back before the stop went through, the one
# still running is restarted, so that it takes up its new words.
def test_a_service_wanted_again_after_a_failed_stop_is_restarted(machine: _Machine) -> None:
	machine.sync({"Sandbox": ["boil"]})
	machine.refused = {_SANDBOX: "Access denied"}
	machine.sync({})
	machine.refused = {}
	assert machine.sync({"Sandbox": ["simmer"]})["restarted"] == [_SANDBOX]
	assert machine.listed() == "Subconcepts-Grove-Instances-Sandbox\n"


# service_name
#
# Each service is named for the path of its `@Grove` from the `@Orchard`, escaped as
# `systemd-escape` escapes a name, so no two paths give one name.
@pytest.mark.parametrize(
	("grove", "name"),
	[
		("Attributes/Heirloom Grove", "tea-kettle@Attributes-Heirloom\\x20Grove.service"),
		("Subconcepts/Grove/Instances/Guest Book", "tea-kettle@Subconcepts-Grove-Instances-Guest\\x20Book.service"),
		("Subconcepts/Grove/Instances/Bake-Off", "tea-kettle@Subconcepts-Grove-Instances-Bake\\x2dOff.service"),
		("Subconcepts/Grove/Instances/Café", "tea-kettle@Subconcepts-Grove-Instances-Caf\\xc3\\xa9.service"),
		(".hidden", "tea-kettle@\\x2ehidden.service"),
	],
)
def test_a_service_is_named_for_the_path_of_its_grove(machine: _Machine, grove: str, name: str) -> None:
	assert operating_system_service_py_module.service_name(machine.kind, grove=machine.orchard / grove) == name


# service_is_kept, service_runs
#
# The `@Agent` asks after a Tea Kettle...


# ...and Guest Book's is kept from its first sync on, and Sandbox has none.
def test_a_service_is_kept_once_a_sync_has_started_it(machine: _Machine) -> None:
	guest_book, sandbox = machine.grove("Guest Book"), machine.grove("Sandbox")
	assert operating_system_service_py_module.service_is_kept(machine.kind, grove=guest_book) is False
	machine.sync({"Guest Book": ["boil"]})
	assert operating_system_service_py_module.service_is_kept(machine.kind, grove=guest_book) is True
	assert operating_system_service_py_module.service_is_kept(machine.kind, grove=sandbox) is False


# ...and it runs, or it is kept and has failed.
@pytest.mark.parametrize(("answer", "runs"), [((0, "active\n", ""), True), ((3, "failed\n", ""), False)])
def test_a_service_runs_where_systemd_gives_it_as_active(
	machine: _Machine, answer: tuple[int, str, str], runs: bool
) -> None:
	machine.answers["is-active"] = answer
	grove = machine.grove("Guest Book")
	assert operating_system_service_py_module.service_runs(machine.kind, grove=grove, run=machine.run) is runs


# restart_service
#
# The `@Operating System` refuses a restart, and its own word is passed on.
def test_a_restart_that_is_refused_says_why(machine: _Machine) -> None:
	machine.answers["restart"] = (1, "", "Unit is masked.\n")
	with pytest.raises(operating_system_py_module.OperatingSystemError, match="did not restart .*: Unit is masked"):
		operating_system_service_py_module.restart_service(machine.kind, grove=machine.grove("Guest Book"), run=machine.run)


# ...and one that goes through makes good a start that failed, so the next sync leaves the
# Tea Kettle as it is, stopped by Robin or not.
def test_a_restart_settles_a_start_that_failed(machine: _Machine) -> None:
	machine.refused = {_GUEST_BOOK: "Unit is masked."}
	machine.sync({"Guest Book": ["boil"]})
	machine.refused = {}
	operating_system_service_py_module.restart_service(machine.kind, grove=machine.grove("Guest Book"), run=machine.run)
	done = len(machine.ran)
	machine.sync({"Guest Book": ["boil"]})
	assert machine.ran[done:] == []


# install_files, view_file
#
# The `@Agent` asks what has to be in place, for an `@Orchard` under a folder with a
# space in its name...


# ...and the template runs, as Robin, the `@Grove` its instance names, in a view of
# the disk that holds that `@Grove` alone, with no privilege gained. It starts again
# two seconds after it stops, however often that is.
def test_the_template_runs_a_grove_in_a_view_of_its_own() -> None:
	assert _files()["service template"] == (
		"/etc/systemd/system/tea-kettle@.service",
		"# The `@Tea Kettle` of the `@Grove` at %I, which sees that `@Grove` alone.\n"
		"[Unit]\n"
		"Description=@Tea Kettle of %I\n"
		"StartLimitIntervalSec=0\n"
		"\n"
		"[Service]\n"
		"User=robin\n"
		"WorkingDirectory=/home/robin/My Orchard/%I\n"
		'ExecStart=/usr/bin/xargs --arg-file "/home/robin/My Orchard/%I/.cache/tea-kettle" --delimiter \\n '
		'--no-run-if-empty "/home/robin/My Orchard/%I/bin/kettle" "-q" "/home/robin/My Orchard/%I/kettle.txt"\n'
		"Restart=always\n"
		"RestartSec=2\n"
		"NoNewPrivileges=yes\n"
		"ProtectHome=tmpfs\n"
		'BindPaths="/home/robin/My Orchard/%I"\n',
	)


# ...and the rule lets Robin's account start, stop and restart a Tea Kettle, and
# leaves each other unit and each other verb to polkit's own rules.
def test_the_rule_lets_robin_start_stop_and_restart_this_kind_alone() -> None:
	path, rule = _files()["service rule"]
	assert path == "/usr/share/polkit-1/rules.d/50-tea-kettle.rules"
	assert 'subject.user !== "robin"' in rule
	assert '"org.freedesktop.systemd1.manage-units"' in rule
	assert "/^tea-kettle@.+\\.service$/.test(unit)" in rule
	assert '["start", "stop", "restart"].indexOf(verb)' in rule
	assert rule.count("polkit.Result.YES") == 1


# ...and the boot service, as Robin, starts each Tea Kettle the last sync listed in
# the `@Heirloom`, and starts with the `@Machine`.
def test_the_boot_service_starts_what_the_last_sync_listed() -> None:
	path, text = _files()["boot service"]
	assert path == "/etc/systemd/system/tea-kettles.service"
	assert "Type=oneshot\nUser=robin\n" in text
	assert (
		'ExecStart=/usr/bin/xargs --arg-file "/home/robin/My Orchard/Attributes/Heirloom Grove/.cache/tea-kettles" --delimiter \\n '
		"--no-run-if-empty -I {} systemctl --no-ask-password --no-block start tea-kettle@{}.service\n"
	) in text
	assert text.endswith("[Install]\nWantedBy=multi-user.target\n")


# ...and a service a package installed, such as a teapot, is given a view that holds
# the `@Orchard` alone, which it only reads.
def test_a_view_shows_an_installed_service_the_orchard_alone() -> None:
	assert operating_system_service_py_module.view_file(
		"teapot", title="The teapot", orchard=_ROBINS_ORCHARD, owner="kitchen", command=_TEAPOT
	) == {
		"name": "teapot view",
		"path": "/etc/systemd/system/teapot.service.d/kitchen.conf",
		"text": (
			"# The teapot sees the `@Orchard` alone, and only reads it.\n"
			"[Service]\n"
			"ProtectHome=tmpfs\n"
			'BindReadOnlyPaths="/home/robin/My Orchard"\n'
		),
	}


# ...But the `@Orchard` sits at a path systemd would misread, or the account has a
# name no account has, and nothing is given.
@pytest.mark.parametrize(
	("orchard", "user", "reason"),
	[
		("/home/robin/Orchard: Spring", "robin", "the path of the `@Orchard` holds"),
		("/home/robin/100% Orchard", "robin", "the path of the `@Orchard` holds"),
		("/home/robin/My Orchard", 'robin"', "is no name an account of the `@Machine` has"),
	],
)
def test_what_systemd_or_polkit_would_misread_is_refused(orchard: str, user: str, reason: str) -> None:
	with pytest.raises(ValueError, match=re.escape(reason)):
		operating_system_service_py_module.install_files(_kind(Path(orchard)), user=user)


# install_file_lacks
#
# The `@Agent` checks each file it put in place...


# ...and each stands.
def test_a_file_that_stands_lacks_nothing(machine: _Machine) -> None:
	assert [machine.lacks(name) for name in _FILES] == [None, None, None]


# ...But one is missing, or was changed since.
def test_a_file_that_is_missing_or_differs_says_so(machine: _Machine) -> None:
	machine.install_file("service rule").unlink()
	machine.install_file("service template").write_text("[Service]\n", encoding="utf-8")
	assert "is missing" in (machine.lacks("service rule") or "")
	assert "differs from the text the install writes" in (machine.lacks("service template") or "")


# ...But the boot service was never turned on, so nothing would start with the
# `@Machine`.
def test_a_boot_service_that_is_not_turned_on_says_so(machine: _Machine) -> None:
	machine.answers["show"] = (0, "LoadState=loaded\nActiveState=inactive\nUnitFileState=disabled", "")
	assert machine.lacks("boot service") == "tea-kettles.service is disabled, so it does not start at boot"
	assert machine.lacks("service template") is None


# service_state
#
# The `@Agent` asks after the teapot, a service its own package installed.
@pytest.mark.parametrize(
	("answer", "state"),
	[
		((0, "LoadState=not-found\nActiveState=inactive\nUnitFileState=", ""), (False, False, False)),
		((0, "LoadState=loaded\nActiveState=active\nUnitFileState=disabled", ""), (True, True, False)),
		((0, "LoadState=loaded\nActiveState=active\nUnitFileState=enabled", ""), (True, True, True)),
	],
)
def test_the_state_of_an_installed_service(
	machine: _Machine, answer: tuple[int, str, str], state: tuple[bool, bool, bool]
) -> None:
	machine.answers["show"] = answer
	found = operating_system_service_py_module.service_state("teapot", run=machine.run)
	assert (found["installed"], found["running"], found["starts_with_machine"]) == state


# A failed read says why it failed and leaves both services' settings unknown.
@pytest.mark.parametrize("reason", ["System has not been booted with systemd", "Access denied"])
def test_a_failed_query_preserves_the_reason(machine: _Machine, reason: str) -> None:
	machine.answers["show"] = (1, "", reason)
	with pytest.raises(operating_system_py_module.OperatingSystemError, match=reason):
		operating_system_service_py_module.service_state("teapot", run=machine.run)
	lacks = machine.lacks("boot service")
	assert reason in lacks
	assert "does not start" not in lacks


@pytest.mark.parametrize("reply", ["LoadState=masked", "LoadState=error", "ActiveState=inactive", "LoadState=loaded"])
def test_an_unusable_reply_reports_the_problem(machine: _Machine, reply: str) -> None:
	machine.answers["show"] = (0, reply, "")
	with pytest.raises(operating_system_py_module.OperatingSystemError, match="teapot"):
		operating_system_service_py_module.service_state("teapot", run=machine.run)


# reader_socket_mode

def test_the_reader_shares_the_socket_with_the_group_of_its_caller() -> None:
	assert operating_system_service_py_module.reader_socket_mode() == 0o660


def test_the_reader_and_its_caller_on_a_mac_share_one_account(mac: _Mac) -> None:
	assert operating_system_service_py_module.reader_socket_mode() == 0o600


# service_config_folder, service_holds_loopback_port
#
# The `@Agent` asks where the teapot keeps its config, and whether it may answer on
# port 80 of the `@Machine` itself. Its package gives it both.
def test_an_installed_service_keeps_its_config_under_etc_and_holds_port_80() -> None:
	assert operating_system_service_py_module.service_config_folder("teapot") == Path("/etc/teapot")
	assert operating_system_service_py_module.service_holds_loopback_port("teapot", port=80) is True


# On a Mac
#
# Robin opens the same `@Orchard` on a Mac, and the `@Agent` brings each Tea Kettle
# in line there...


# ...and Guest Book's is written as a LaunchAgent of Robin's own and loaded, with no root.
# The LaunchAgent runs the Tea Kettle on the words in the `@Grove`, in a view that closes
# every home folder and opens that `@Grove` alone, and writes nowhere else but where
# a program keeps things for a moment. launchd starts it at login, and again two
# seconds after it stops.
def test_a_new_service_on_a_mac_is_an_launch_agent_in_a_view_of_its_grove(mac: _Mac) -> None:
	assert mac.sync({"Guest Book": ["boil", "--cup", "Robin's Cup"]}) == {
		"written": [_GUEST_BOOK_LAUNCH_AGENT],
		"removed": [],
		"started": [_GUEST_BOOK_LAUNCH_AGENT],
		"restarted": [],
		"failed": {},
	}
	grove = mac.grove("Guest Book")
	assert (grove / ".cache/tea-kettle").read_text(encoding="utf-8") == "boil\n--cup\nRobin's Cup\n"
	assert mac.ran == [
		["launchctl", "print", f"gui/501/{_GUEST_BOOK_LAUNCH_AGENT}"],
		["launchctl", "bootstrap", "gui/501", str(mac.launch_agent(_GUEST_BOOK_LAUNCH_AGENT))],
	]
	assert plistlib.loads(mac.launch_agent(_GUEST_BOOK_LAUNCH_AGENT).read_bytes()) == {
		"Label": _GUEST_BOOK_LAUNCH_AGENT,
		"ProgramArguments": [
			"/usr/bin/sandbox-exec",
			"-p",
			"(version 1)\n"
			"(allow default)\n"
			"(deny file-write*)\n"
			'(deny file-read* (subpath "/Users"))\n'
			f'(allow file-read* file-write* (subpath "{grove}"))\n'
			'(allow file-write* (subpath "/dev"))\n'
			'(allow file-write* (subpath "/private/tmp"))\n'
			'(allow file-write* (subpath "/private/var/tmp"))\n'
			'(allow file-write* (subpath "/private/var/folders"))\n',
			"/bin/sh",
			"-c",
			'IFS="\n"; set -f; exec "$@" $(cat "$0")',
			f"{grove}/.cache/tea-kettle",
			f"{grove}/bin/kettle",
			"-q",
			f"{grove}/kettle.txt",
		],
		"WorkingDirectory": str(grove),
		"RunAtLoad": True,
		"KeepAlive": True,
		"ThrottleInterval": 2,
		"StandardOutPath": f"{mac.home}/Library/Logs/{_GUEST_BOOK_LAUNCH_AGENT}.log",
		"StandardErrorPath": f"{mac.home}/Library/Logs/{_GUEST_BOOK_LAUNCH_AGENT}.log",
	}


# ...and the one whose words changed is restarted where it stands, since it reads
# its words as it starts.
def test_a_service_on_a_mac_that_changed_is_restarted(mac: _Mac) -> None:
	mac.sync({"Guest Book": ["boil"], "Sandbox": ["boil"]})
	done = len(mac.ran)
	changed = mac.sync({"Guest Book": ["simmer"], "Sandbox": ["boil"]})
	assert (changed["written"], changed["started"], changed["restarted"]) == ([_GUEST_BOOK_LAUNCH_AGENT], [], [_GUEST_BOOK_LAUNCH_AGENT])
	assert mac.ran[done:] == [
		["launchctl", "print", f"gui/501/{_GUEST_BOOK_LAUNCH_AGENT}"],
		["launchctl", "kickstart", "-k", f"gui/501/{_GUEST_BOOK_LAUNCH_AGENT}"],
	]


# ...and the one that is no longer wanted is let go, and its LaunchAgent is taken away,
# so no later login starts it.
def test_a_service_on_a_mac_no_longer_wanted_is_taken_off(mac: _Mac) -> None:
	mac.sync({"Guest Book": ["boil"], "Sandbox": ["boil"]})
	done = len(mac.ran)
	assert mac.sync({"Guest Book": ["boil"]})["removed"] == [_SANDBOX_LAUNCH_AGENT]
	assert mac.ran[done:] == [
		["launchctl", "print", f"gui/501/{_SANDBOX_LAUNCH_AGENT}"],
		["launchctl", "bootout", f"gui/501/{_SANDBOX_LAUNCH_AGENT}"],
	]
	assert mac.loaded == {_GUEST_BOOK_LAUNCH_AGENT}
	assert not mac.launch_agent(_SANDBOX_LAUNCH_AGENT).exists()
	assert mac.launch_agent(_GUEST_BOOK_LAUNCH_AGENT).is_file()


# ...But launchd will not load Guest Book's. The report says why, and Sandbox's is
# started all the same.
def test_one_service_launchd_refuses_holds_no_other_back(mac: _Mac) -> None:
	mac.refused = {_GUEST_BOOK_LAUNCH_AGENT: "Bootstrap failed: 5: Input/output error"}
	done = mac.sync({"Guest Book": ["boil"], "Sandbox": ["boil"]})
	assert done["started"] == [_SANDBOX_LAUNCH_AGENT]
	assert done["failed"] == {
		_GUEST_BOOK_LAUNCH_AGENT: f"launchd did not start {_GUEST_BOOK_LAUNCH_AGENT}: Bootstrap failed: 5: Input/output error"
	}


# ...and the next sync loads it, where launchd now will.
def test_a_start_that_launchd_refused_is_tried_again(mac: _Mac) -> None:
	mac.refused = {_GUEST_BOOK_LAUNCH_AGENT: "Bootstrap failed: 5: Input/output error"}
	mac.sync({"Guest Book": ["boil"]})
	mac.refused = {}
	assert mac.sync({"Guest Book": ["boil"]})["failed"] == {}
	assert mac.loaded == {_GUEST_BOOK_LAUNCH_AGENT}


# Robin keeps a `@Grove` named Café, and one named "Shed". Each LaunchAgent runs in the
# folder its `@Grove` has, and its view holds the quotes as the profile reads them.
@pytest.mark.parametrize(
	("grove", "label", "opened"),
	[
		("Café", "tea-kettle@Subconcepts-Grove-Instances-Caf\\xc3\\xa9", "Subconcepts/Grove/Instances/Café"),
		('"Shed"', "tea-kettle@Subconcepts-Grove-Instances-\\x22Shed\\x22", 'Subconcepts/Grove/Instances/\\"Shed\\"'),
	],
)
def test_an_launch_agent_runs_in_the_folder_of_its_grove(mac: _Mac, grove: str, label: str, opened: str) -> None:
	mac.grove(grove).mkdir()
	assert mac.sync({grove: ["boil"]})["started"] == [label]
	launch_agent = plistlib.loads(mac.launch_agent(label).read_bytes())
	assert launch_agent["WorkingDirectory"] == str(mac.grove(grove))
	assert f'(allow file-read* file-write* (subpath "{mac.orchard}/{opened}"))\n' in launch_agent["ProgramArguments"][2]


# The `@Agent` asks after a Tea Kettle on the Mac, and it runs, or launchd holds no
# such LaunchAgent.
def test_a_service_on_a_mac_runs_where_launchd_gives_it_as_running(mac: _Mac) -> None:
	guest_book, sandbox = mac.grove("Guest Book"), mac.grove("Sandbox")
	mac.sync({"Guest Book": ["boil"]})
	assert operating_system_service_py_module.service_runs(mac.kind, grove=guest_book, run=mac.run) is True
	assert operating_system_service_py_module.service_runs(mac.kind, grove=sandbox, run=mac.run) is False


# The code of Guest Book's Tea Kettle changed, and the `@Agent` restarts it...


# ...and it is restarted where it stands.
def test_a_restart_on_a_mac_starts_the_program_again(mac: _Mac) -> None:
	mac.sync({"Guest Book": ["boil"]})
	done = len(mac.ran)
	operating_system_service_py_module.restart_service(mac.kind, grove=mac.grove("Guest Book"), run=mac.run)
	assert mac.ran[done:] == [
		["launchctl", "print", f"gui/501/{_GUEST_BOOK_LAUNCH_AGENT}"],
		["launchctl", "kickstart", "-k", f"gui/501/{_GUEST_BOOK_LAUNCH_AGENT}"],
	]


# ...But Robin had let it go by hand, so it is loaded again.
def test_a_restart_on_a_mac_loads_an_launch_agent_that_was_let_go(mac: _Mac) -> None:
	mac.sync({"Guest Book": ["boil"]})
	mac.loaded.clear()
	operating_system_service_py_module.restart_service(mac.kind, grove=mac.grove("Guest Book"), run=mac.run)
	assert mac.ran[-1] == ["launchctl", "bootstrap", "gui/501", str(mac.launch_agent(_GUEST_BOOK_LAUNCH_AGENT))]
	assert mac.loaded == {_GUEST_BOOK_LAUNCH_AGENT}


# ...But the kind runs another program since the last sync, so the LaunchAgent is written
# again, and launchd lets go of the one it holds before it loads the new one.
def test_a_restart_on_a_mac_loads_an_launch_agent_whose_file_changed(mac: _Mac) -> None:
	mac.sync({"Guest Book": ["boil"]})
	mac.launch_agent(_GUEST_BOOK_LAUNCH_AGENT).write_text("an older LaunchAgent", encoding="utf-8")
	done = len(mac.ran)
	operating_system_service_py_module.restart_service(mac.kind, grove=mac.grove("Guest Book"), run=mac.run)
	assert [argv[1] for argv in mac.ran[done:]] == ["print", "bootout", "print", "bootstrap"]
	assert plistlib.loads(mac.launch_agent(_GUEST_BOOK_LAUNCH_AGENT).read_bytes())["Label"] == _GUEST_BOOK_LAUNCH_AGENT


# The `@Agent` asks what has to be in place on the Mac before a Tea Kettle is
# started, and nothing waits on root: each LaunchAgent is Robin's own, written as it is
# started.
def test_a_kind_on_a_mac_waits_on_no_file(mac: _Mac) -> None:
	assert operating_system_service_py_module.install_files(mac.kind, user="robin") == []


# Homebrew gives the teapot and starts no service for it, so on a Mac its view is
# the whole LaunchAgent: the teapot, run on what the `@Agent` names, reads the `@Orchard`
# alone of all that sits in a home folder, and keeps what is its own under Homebrew.
def test_a_view_on_a_mac_is_an_launch_agent_that_runs_the_installed_service(monkeypatch: pytest.MonkeyPatch) -> None:
	_on_a_mac(monkeypatch, home=Path("/Users/robin"), homebrew=Path("/opt/homebrew"))
	view = operating_system_service_py_module.view_file(
		"teapot", title="The teapot", orchard=Path("/Users/robin/My Orchard"), owner="kitchen", command=_TEAPOT
	)
	assert (view["name"], view["path"]) == ("teapot view", "/Users/robin/Library/LaunchAgents/orchard-teapot.plist")
	assert plistlib.loads(view["text"].encode("utf-8")) == {
		"Label": "orchard-teapot",
		"ProgramArguments": [
			"/usr/bin/sandbox-exec",
			"-p",
			"(version 1)\n"
			"(allow default)\n"
			"(deny file-write*)\n"
			'(deny file-read* (subpath "/Users"))\n'
			'(allow file-read* (subpath "/Users/robin/My Orchard"))\n'
			'(allow file-read* file-write* (subpath "/opt/homebrew/var/teapot"))\n'
			'(allow file-read-metadata (literal "/Users"))\n'
			'(allow file-read-metadata (literal "/Users/robin"))\n'
			'(allow file-write* (subpath "/dev"))\n'
			'(allow file-write* (subpath "/private/tmp"))\n'
			'(allow file-write* (subpath "/private/var/tmp"))\n'
			'(allow file-write* (subpath "/private/var/folders"))\n',
			"/opt/homebrew/bin/teapot",
			"steep",
			"--pot",
			"blue",
		],
		"EnvironmentVariables": {
			"HOME": "/opt/homebrew/var/teapot",
			"XDG_CONFIG_HOME": "/opt/homebrew/var/teapot",
			"XDG_DATA_HOME": "/opt/homebrew/var/teapot",
		},
		"RunAtLoad": True,
		"KeepAlive": True,
		"ThrottleInterval": 2,
		"StandardOutPath": "/Users/robin/Library/Logs/orchard-teapot.log",
		"StandardErrorPath": "/Users/robin/Library/Logs/orchard-teapot.log",
	}


# The `@Agent` put the LaunchAgent of the teapot in place, and checks it...


# ...and launchd holds it.
def test_an_launch_agent_that_is_loaded_lacks_nothing(mac: _Mac) -> None:
	view = mac.teapot_view()
	mac.loaded.add("orchard-teapot")
	assert operating_system_service_py_module.install_file_lacks(view, run=mac.run) is None


# ...But the file was written and never loaded, so nothing keeps the teapot running.
def test_an_launch_agent_that_was_never_loaded_says_so(mac: _Mac) -> None:
	view = mac.teapot_view()
	assert (
		operating_system_service_py_module.install_file_lacks(view, run=mac.run)
		== "orchard-teapot is not loaded, so launchd does not keep it running"
	)


# The `@Agent` asks after the teapot on the Mac...


# ...and Homebrew has not installed it, or has and its LaunchAgent is not in place, or
# the LaunchAgent is loaded from Robin's own folder and runs.
def test_the_state_of_an_installed_service_on_a_mac(mac: _Mac) -> None:
	assert _state(mac) == (False, False, False)
	(mac.homebrew / "bin/teapot").write_text("", encoding="utf-8")
	assert _state(mac) == (True, False, False)
	mac.teapot_view()
	mac.loaded.add("orchard-teapot")
	assert _state(mac) == (True, True, True)


# ...But Robin reaches the Mac from another `@Machine` and is not logged in at its
# screen, where launchd keeps their LaunchAgents.
def test_a_mac_nobody_is_logged_in_at_says_so(mac: _Mac) -> None:
	mac.logged_in = False
	with pytest.raises(operating_system_py_module.OperatingSystemError, match="launchd keeps no LaunchAgent for this account"):
		operating_system_service_py_module.service_state("teapot", run=mac.run)


# The `@Agent` asks where the teapot keeps its config on the Mac, and whether it
# may answer on port 80 of the `@Machine` itself. Its config sits under Homebrew,
# and macOS keeps each port below 1024 there for root.
def test_an_installed_service_on_a_mac_keeps_its_config_under_homebrew_and_holds_no_low_port(mac: _Mac) -> None:
	assert operating_system_service_py_module.service_config_folder("teapot") == mac.homebrew / "etc/teapot"
	assert operating_system_service_py_module.service_holds_loopback_port("teapot", port=80) is False
	assert operating_system_service_py_module.service_holds_loopback_port("teapot", port=2015) is True


# An `@Operating System` with no way to keep the bounds
#
# Robin opens the same `@Orchard` on Windows. No Tea Kettle is run there without its
# bounds: each way to start one refuses, and nothing is run.
def test_no_service_runs_where_its_bounds_cannot_be_kept(machine: _Machine, monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setattr(operating_system_py_module, "this_system", lambda: "Windows OS")
	with pytest.raises(operating_system_py_module.OperatingSystemError, match="`@Windows OS` has no way to keep a service within its bounds"):
		machine.sync({"Guest Book": ["boil"]})
	with pytest.raises(operating_system_py_module.OperatingSystemError, match="`@Windows OS` has no way to keep a service within its bounds"):
		operating_system_service_py_module.install_files(machine.kind, user="robin")
	assert machine.ran == []


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

_ROBINS_ORCHARD = Path("/home/robin/My Orchard")
_GUEST_BOOK = "tea-kettle@Subconcepts-Grove-Instances-Guest\\x20Book.service"
_SANDBOX = "tea-kettle@Subconcepts-Grove-Instances-Sandbox.service"
_FILES = ("service template", "service rule", "boot service")
# What launchd calls each Tea Kettle on the Mac.
_GUEST_BOOK_LAUNCH_AGENT = "tea-kettle@Subconcepts-Grove-Instances-Guest\\x20Book"
_SANDBOX_LAUNCH_AGENT = "tea-kettle@Subconcepts-Grove-Instances-Sandbox"
# What runs the teapot, where its package starts no service for it.
_TEAPOT = ("teapot", "steep", "--pot", "blue")


def _kind(orchard: Path) -> operating_system_service_py_module.ServiceKind:
	return operating_system_service_py_module.ServiceKind(
		name="tea-kettle", title="Tea Kettle", orchard=orchard, command=("bin/kettle", "-q", "kettle.txt")
	)


# Each file of the kind for Robin's `@Orchard`, by its name: its path, and its text.
def _files() -> dict[str, tuple[str, str]]:
	files = operating_system_service_py_module.install_files(_kind(_ROBINS_ORCHARD), user="robin")
	return {install_file["name"]: (install_file["path"], install_file["text"]) for install_file in files}


@dataclass
class _Machine:
	orchard: Path
	system_folder: Path
	# What a `@Command - Run` of systemd answers, by its verb: its exit code, what
	# it prints, and what it says on standard error.
	answers: dict[str, tuple[int, str, str]] = field(
		default_factory=lambda: {"show": (0, "LoadState=loaded\nActiveState=inactive\nUnitFileState=enabled", "")}
	)
	# What systemd says of each service it refuses, by its name.
	refused: dict[str, str] = field(default_factory=dict)
	# Each `@Command - Line` run, in order.
	ran: list[list[str]] = field(default_factory=list)

	@property
	def kind(self) -> operating_system_service_py_module.ServiceKind:
		return _kind(self.orchard)

	def grove(self, name: str) -> Path:
		return orchard_py_module.groves_folder(self.orchard) / name

	def run(self, argv: Sequence[str], *, stdin: str | None = None) -> subprocess.CompletedProcess[str]:
		self.ran.append(list(argv))
		verb = next(word for word in argv[1:] if not word.startswith("--"))
		code, printed, said = self.answers.get(verb, (0, "", ""))
		if argv[-1] in self.refused:
			code, said = 1, self.refused[argv[-1]]
		return subprocess.CompletedProcess(list(argv), returncode=code, stdout=printed, stderr=said)

	def sync(self, words: dict[str, Sequence[str]]) -> dict:
		return operating_system_service_py_module.sync_services(
			self.kind, words={self.grove(name): given for name, given in words.items()}, run=self.run
		)

	def listed(self) -> str:
		return (orchard_py_module.heirloom_folder(self.orchard) / ".cache/tea-kettles").read_text(encoding="utf-8")

	def _install_files(self) -> dict[str, dict]:
		files = operating_system_service_py_module.install_files(self.kind, user="robin", system_folder=self.system_folder)
		return {install_file["name"]: install_file for install_file in files}

	def install_file(self, name: str) -> Path:
		return Path(self._install_files()[name]["path"])

	def lacks(self, name: str) -> str | None:
		return operating_system_service_py_module.install_file_lacks(self._install_files()[name], run=self.run)


@pytest.fixture(autouse=True)
def on_ubuntu(monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setattr(operating_system_py_module, "this_system", lambda: "Ubuntu OS")


# The Mac Robin opens the `@Orchard` on: the home folder, the folder Homebrew
# installs under, and what launchd holds.
@dataclass
class _Mac:
	orchard: Path
	home: Path
	homebrew: Path
	# The label of each LaunchAgent launchd holds.
	loaded: set[str] = field(default_factory=set)
	# What launchd says of each LaunchAgent it will not load, by its label.
	refused: dict[str, str] = field(default_factory=dict)
	# Whether Robin is logged in at the screen of the Mac.
	logged_in: bool = True
	# Each `@Command - Line` run, in order.
	ran: list[list[str]] = field(default_factory=list)

	@property
	def kind(self) -> operating_system_service_py_module.ServiceKind:
		return _kind(self.orchard)

	def grove(self, name: str) -> Path:
		return orchard_py_module.groves_folder(self.orchard) / name

	def launch_agent(self, label: str) -> Path:
		return self.home / "Library/LaunchAgents" / f"{label}.plist"

	def run(self, argv: Sequence[str], *, stdin: str | None = None) -> subprocess.CompletedProcess[str]:
		self.ran.append(list(argv))
		verb, last = argv[1], argv[-1]
		label = Path(last).stem if verb == "bootstrap" else last.removeprefix("gui/501/")
		code, printed, said = 0, "", ""
		if verb == "print" and last == "gui/501":
			code = 0 if self.logged_in else 113
		elif verb == "print" and label in self.loaded:
			printed = f"gui/501/{label} = {{\n\tstate = running\n\tendpoints = {{\n\t\tstate = active\n\t}}\n}}\n"
		elif verb == "print":
			code, said = 113, f'Bad request.\nCould not find service "{label}" in domain for user gui: 501\n'
		elif verb == "bootstrap" and label in self.refused:
			code, said = 5, self.refused[label]
		elif verb == "bootstrap":
			self.loaded.add(label)
		elif verb == "bootout":
			self.loaded.discard(label)
		return subprocess.CompletedProcess(list(argv), returncode=code, stdout=printed, stderr=said)

	def sync(self, words: dict[str, Sequence[str]]) -> dict:
		return operating_system_service_py_module.sync_services(
			self.kind, words={self.grove(name): given for name, given in words.items()}, run=self.run
		)

	# The LaunchAgent of the teapot, written where the install puts it.
	def teapot_view(self) -> dict:
		view = operating_system_service_py_module.view_file(
			"teapot", title="The teapot", orchard=self.orchard, owner="kitchen", command=_TEAPOT
		)
		Path(view["path"]).parent.mkdir(parents=True, exist_ok=True)
		Path(view["path"]).write_text(view["text"], encoding="utf-8")
		return view


# The process runs on a Mac as Robin, whose home folder and Homebrew sit where given.
def _on_a_mac(monkeypatch: pytest.MonkeyPatch, *, home: Path, homebrew: Path) -> None:
	monkeypatch.setattr(operating_system_py_module, "this_system", lambda: "Mac OS")
	monkeypatch.setenv("HOME", str(home))
	monkeypatch.setattr(os, "getuid", lambda: 501)
	monkeypatch.setattr(shutil, "which", lambda command: str(homebrew / "bin" / command))


# How the teapot stands on the Mac: installed, running, and started with the `@Machine`.
def _state(mac: _Mac) -> tuple[bool, bool, bool]:
	found = operating_system_service_py_module.service_state("teapot", run=mac.run)
	return (found["installed"], found["running"], found["starts_with_machine"])


# The Mac as the Scenario tells it: the same `@Orchard`, with no Tea Kettle yet.
@pytest.fixture
def mac(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stage_orchard) -> _Mac:
	staged = _Mac(orchard=tmp_path / "Users/robin/Orchard", home=tmp_path / "Users/robin", homebrew=tmp_path / "opt/homebrew")
	stage_orchard(staged.orchard, ("Guest Book", "Sandbox"))
	(staged.homebrew / "bin").mkdir(parents=True)
	_on_a_mac(monkeypatch, home=staged.home, homebrew=staged.homebrew)
	return staged


# The `@Machine` as the Scenario tells it.
@pytest.fixture
def machine(tmp_path: Path, stage_orchard) -> _Machine:
	staged = _Machine(orchard=tmp_path / "home/robin/Orchard", system_folder=tmp_path / "system")
	stage_orchard(staged.orchard, ("Guest Book", "Sandbox"))
	for install_file in staged._install_files().values():
		path = Path(install_file["path"])
		path.parent.mkdir(parents=True, exist_ok=True)
		path.write_text(install_file["text"], encoding="utf-8")
	return staged

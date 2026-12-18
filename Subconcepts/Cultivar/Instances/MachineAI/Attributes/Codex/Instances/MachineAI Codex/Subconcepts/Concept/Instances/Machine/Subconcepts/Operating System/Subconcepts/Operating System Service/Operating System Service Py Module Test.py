import re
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
# The `@Machine` is plain folders under a temporary one. No test runs
# `systemctl`: Staging, at the foot of this file, says what each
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
		'--no-run-if-empty "/home/robin/My Orchard/%I/bin/kettle" "/home/robin/My Orchard/%I/kettle.txt"\n'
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
		"teapot", title="The teapot", orchard=_ROBINS_ORCHARD, owner="kitchen"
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


# ...But this Ubuntu was not started with systemd, which answers nothing.
def test_an_ubuntu_without_systemd_says_so(machine: _Machine) -> None:
	machine.answers["show"] = (1, "", "System has not been booted with systemd")
	with pytest.raises(operating_system_py_module.OperatingSystemError, match="systemd does not answer"):
		operating_system_service_py_module.service_state("teapot", run=machine.run)


# An `@Operating System` with no way to keep the bounds
#
# Robin opens the same `@Orchard` on a Mac. No Tea Kettle is run there without its
# bounds: each way to start one refuses, and nothing is run.
def test_no_service_runs_where_its_bounds_cannot_be_kept(machine: _Machine, monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setattr(operating_system_py_module, "this_system", lambda: "Mac OS")
	with pytest.raises(operating_system_py_module.OperatingSystemError, match="`@Mac OS` has no way to keep a service within its bounds"):
		machine.sync({"Guest Book": ["boil"]})
	with pytest.raises(operating_system_py_module.OperatingSystemError, match="`@Mac OS` has no way to keep a service within its bounds"):
		operating_system_service_py_module.install_files(machine.kind, user="robin")
	assert machine.ran == []


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

_ROBINS_ORCHARD = Path("/home/robin/My Orchard")
_GUEST_BOOK = "tea-kettle@Subconcepts-Grove-Instances-Guest\\x20Book.service"
_SANDBOX = "tea-kettle@Subconcepts-Grove-Instances-Sandbox.service"
_FILES = ("service template", "service rule", "boot service")


def _kind(orchard: Path) -> operating_system_service_py_module.ServiceKind:
	return operating_system_service_py_module.ServiceKind(
		name="tea-kettle", title="Tea Kettle", orchard=orchard, command=("bin/kettle", "kettle.txt")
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

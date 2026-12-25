import os
import shutil
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

import pytest

import check_a_grovehost_machine_entry_point_py_module
import grovehost_machine_entry_point_py_module
import operating_system_py_module


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# Robin keeps an `@Orchard` on their `@Machine - Local`, inside their home folder.
# Caddy came from its package, and Robin's `@Agent` has installed the entry point.
# The main config for `localhost` stands in Caddy's config folder, the
# `@GroveHost Machine Entry Point - Site Config - Folder` beside it is Robin's, the service runs,
# and the drop-in of Caddy's service, the template of each `@GroveHost Program`,
# the rule that lets Robin start one and the boot service stand where the
# install writes them, the boot service turned on.
#
# Each test starts from that `@Machine`, and most take one part of it away to
# read what the report then says. Robin later thinks of renting a
# `@Remote Machine` for the same `@Orchard`, under `robins-orchard.example`.
#
# The `@Machine` is plain folders under a temporary one. Nothing here runs
# `caddy` or `systemctl`: Staging, at the foot of this file, says what each of
# those answers.


# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------

# The entry point is installed, and the report finds nothing lacking.
def test_a_machine_with_its_entry_point_lacks_nothing(machine: _Machine) -> None:
	report = machine.report()
	assert report["ok"] is True
	assert {check["name"]: check["status"] for check in report["checks"]} == dict.fromkeys(_CHECKS, "ok")


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

# entry_point_report
#
# The `@Agent` asks what the `@Machine` Robin works on still lacks...


# ...and with nothing lacking, the report still gives the main config, the
# file it belongs in, and the `@GroveHost Machine Entry Point - Site Config - Folder`.
def test_the_report_gives_the_main_config_and_where_it_goes(machine: _Machine) -> None:
	report = machine.report()
	assert report["orchard"] == str(machine.orchard)
	assert report["address"] == "localhost"
	assert report["main_config"] == grovehost_machine_entry_point_py_module.main_config("localhost")
	assert report["main_config_path"] == str(machine.config_folder / "Caddyfile")
	assert report["grovehost_machine_entry_point_site_config_folder"] == str(machine.config_folder / "sites")


#     ...And it gives each file the install writes beside Caddy's config, with
#        its path and the text it holds.
def test_the_report_gives_each_file_the_install_writes(machine: _Machine) -> None:
	report = machine.report()
	assert [(machine_file["name"], machine_file["path"]) for machine_file in report["machine_files"]] == [
		("caddy view", str(machine.system_folder / "etc/systemd/system/caddy.service.d/grovehost.conf")),
		("service template", str(machine.system_folder / "etc/systemd/system/grovehost-program@.service")),
		("service rule", str(machine.system_folder / "usr/share/polkit-1/rules.d/50-grovehost-program.rules")),
		("boot service", str(machine.system_folder / "etc/systemd/system/grovehost-programs.service")),
		("grovehost-site reader", str(machine.system_folder / "etc/systemd/system/grovehost-site.service")),
	]
	assert report["machine_files"][1]["text"] == _machine_file(machine, name="service template").read_text(encoding="utf-8")


#     ...And asking changed nothing. All it ran was the
#        `@Command - Line`s that only read, and no file on the `@Machine` differs.
def test_the_report_only_reads(machine: _Machine) -> None:
	before = _files(machine)
	machine.report()
	assert machine.ran == [
		["caddy", "--version"],
		["systemctl", "show", "caddy.service", "--property=LoadState,ActiveState,UnitFileState"],
		["systemctl", "show", "grovehost-programs.service", "--property=LoadState,ActiveState,UnitFileState"],
		["systemctl", "show", "grovehost-site.service", "--property=LoadState,ActiveState,UnitFileState"],
	]
	assert _files(machine) == before


# ...But the `@Command` `caddy` gives no answer: the package is not installed.
# Each other check is still made.
def test_a_machine_without_caddy_lacks_it(machine: _Machine) -> None:
	machine.answers["caddy"] = None
	report = machine.report()
	assert report["ok"] is False
	assert _lacking(report) == ["caddy"]
	assert len(report["checks"]) == len(_CHECKS)


# ...But the service is not serving.
#
#     ...Because the `@Operating System` has no systemd to ask.
#     ...Because systemd holds no service of Caddy's.
#     ...Because the service is stopped, as it is kept until an install.
#     ...Because it was started by a raw `systemctl start` and would not
#        start with the `@Machine`.
@pytest.mark.parametrize(
	("answer", "detail"),
	[
		(None, "exit 1"),
		("LoadState=masked\nActiveState=inactive\nUnitFileState=masked", "masked"),
		("LoadState=not-found\nActiveState=inactive\nUnitFileState=", "there is no service `caddy`"),
		("LoadState=loaded\nActiveState=inactive\nUnitFileState=disabled", "does not run, and does not start with the `@Machine`"),
		("LoadState=loaded\nActiveState=active\nUnitFileState=disabled", "runs, and does not start with the `@Machine`"),
	],
)
def test_a_service_that_is_not_serving_is_lacking(machine: _Machine, answer: str | None, detail: str) -> None:
	machine.answers["systemctl"] = answer
	report = machine.report()
	assert _lacking(report) == ["service"]
	assert detail in _check(report, name="service")["detail"]


# ...But the main config is not the one the `@Artifact` calls for.
#
#     ...Because the package's own config still stands in its place.
def test_the_packages_own_config_is_not_the_main_config(machine: _Machine) -> None:
	machine.main_config.write_text(":80 {\n\troot * /usr/share/caddy\n\tfile_server\n}\n", encoding="utf-8")
	report = machine.report()
	assert _lacking(report) == ["main config"]
	assert "differs" in _check(report, name="main config")["detail"]


#     ...Because no file is there at all.
def test_a_missing_main_config_is_lacking(machine: _Machine) -> None:
	machine.main_config.unlink()
	report = machine.report()
	assert _lacking(report) == ["main config"]
	assert "is missing" in _check(report, name="main config")["detail"]


#     ...Because the `@Artifact` gives a domain as the
#        `@GroveHost Machine Entry Point - Address`, as on the `@Remote Machine`
#        Robin rents, and the main config in place is the one for `localhost`.
#        With the main config for that domain in its place, nothing is lacking.
def test_a_remote_calls_for_its_own_main_config(machine: _Machine) -> None:
	assert _lacking(machine.report(address="robins-orchard.example")) == ["main config"]
	machine.main_config.write_text(grovehost_machine_entry_point_py_module.main_config("robins-orchard.example"), encoding="utf-8")
	assert _lacking(machine.report(address="robins-orchard.example")) == []


# ...But the `@GroveHost Machine Entry Point - Site Config - Folder` is not Robin's to write to.
#
#     ...Because it was never made.
def test_a_missing_grovehost_machine_entry_point_site_config_folder_is_lacking(machine: _Machine) -> None:
	shutil.rmtree(machine.grovehost_machine_entry_point_site_config_folder)
	report = machine.report()
	assert _lacking(report) == ["site config folder"]
	assert "is missing" in _check(report, name="site config folder")["detail"]


#     ...Because root made it and it is still root's. The
#        `@GroveHost Machine Entry Point - Site Config - Folder` is as Staging made it, and the
#        user asking is another one.
def test_a_grovehost_machine_entry_point_site_config_folder_that_belongs_to_another_user_is_lacking(
	machine: _Machine, monkeypatch: pytest.MonkeyPatch
) -> None:
	owner = machine.grovehost_machine_entry_point_site_config_folder.stat().st_uid
	monkeypatch.setattr(os, "getuid", lambda: owner + 1)
	report = machine.report()
	assert _lacking(report) == ["site config folder"]
	assert "belongs to another user" in _check(report, name="site config folder")["detail"]


#     ...And Robin's home folder is closed to every other user, as the
#        `@Operating System` made it. Caddy sees the `@Orchard` through its
#        drop-in, so nothing is lacking.
def test_a_closed_home_folder_lacks_nothing(machine: _Machine) -> None:
	machine.home.chmod(0o700)
	assert _lacking(machine.report()) == []


# ...But a file the install writes beside Caddy's config is not as the install
# writes it.
#
#     ...Because the install has not run since this check came, and the file
#        is missing.
#     ...Because Robin moved the `@Orchard`, and the file names where it was.
@pytest.mark.parametrize("name", ["caddy view", "service template", "service rule", "boot service", "grovehost-site reader"])
def test_a_file_the_install_writes_that_is_missing_is_lacking(machine: _Machine, name: str) -> None:
	_machine_file(machine, name=name).unlink()
	report = machine.report()
	assert _lacking(report) == [name]
	assert "is missing" in _check(report, name=name)["detail"]


@pytest.mark.parametrize("name", ["caddy view", "service template", "boot service", "grovehost-site reader"])
def test_a_file_that_names_where_the_orchard_was_is_lacking(machine: _Machine, name: str) -> None:
	path = _machine_file(machine, name=name)
	path.write_text(path.read_text(encoding="utf-8").replace(str(machine.orchard), "/home/robin/Old Orchard"), encoding="utf-8")
	report = machine.report()
	assert _lacking(report) == [name]
	assert "differs from the text the install writes" in _check(report, name=name)["detail"]


#     ...Because the rule stands where polkit keeps it from every account but
#        its own, so the check cannot read it.
def test_a_rule_this_account_cannot_read_is_lacking(machine: _Machine) -> None:
	_machine_file(machine, name="service rule").chmod(0o000)
	if os.access(_machine_file(machine, name="service rule"), os.R_OK):
		pytest.skip("this account reads every file, as root does")
	report = machine.report()
	assert _lacking(report) == ["service rule"]
	assert "cannot be read by this account" in _check(report, name="service rule")["detail"]


# ...But the boot service is in place and not turned on, so nothing starts at boot.
def test_a_boot_service_that_is_not_enabled_is_lacking(machine: _Machine) -> None:
	machine.boot_service_state = "disabled"
	report = machine.report()
	assert _lacking(report) == ["boot service"]
	assert "grovehost-programs.service is disabled" in _check(report, name="boot service")["detail"]


# ...But Robin keeps the `@Orchard` at a path with a colon in it, which systemd
# reads as its own, so no file can be written for it, and the report says why.
def test_an_orchard_whose_path_systemd_would_misread_lacks_them_all(machine: _Machine, tmp_path: Path) -> None:
	machine.orchard = tmp_path / "home/robin/Orchard: Spring"
	report = machine.report()
	assert _lacking(report) == ["machine files"]
	assert "the path of the `@Orchard` holds" in _check(report, name="machine files")["detail"]
	assert report["machine_files"] == []


# ...and Robin opens the same `@Orchard` on a Mac, with the entry point installed
# there. The install writes LaunchAgents for Caddy and the reader, in Robin's
# own folder, and the main config has Caddy answer on port 2015.
def test_a_mac_with_its_entry_point_lacks_nothing(machine: _Machine, monkeypatch: pytest.MonkeyPatch) -> None:
	_move_to_a_mac(machine, monkeypatch=monkeypatch)
	report = machine.report()
	assert report["ok"] is True
	assert [check["name"] for check in report["checks"]] == ["caddy", "service", "main config", "site config folder", "caddy view", "grovehost-site reader"]
	assert [machine_file["path"] for machine_file in report["machine_files"]] == [
		str(machine.system_folder / machine.home.relative_to("/") / "Library/LaunchAgents/orchard-caddy.plist"),
		str(machine.system_folder / machine.home.relative_to("/") / "Library/LaunchAgents/orchard-grovehost-site.plist")
	]
	assert "\thttp_port 2015\n" in report["main_config"]


# ...But Robin opens the `@Orchard` on Windows, which keeps no service. The report
# says so, and gives no file to put in place.
def test_an_operating_system_that_keeps_no_service_lacks_the_service(machine: _Machine, monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setattr(operating_system_py_module, "this_system", lambda: "Windows OS")
	report = machine.report()
	assert _lacking(report) == ["service"]
	assert _check(report, name="service")["detail"] == (
		"`@Windows OS` has no way to keep a service within its bounds, and the entry point runs as a service"
	)
	assert (report["ok"], report["main_config"], report["main_config_path"], report["machine_files"]) == (False, None, None, [])


# ---------------------------------------------------------------------------
# Private Unit Tests
# ---------------------------------------------------------------------------

# None.


# ---------------------------------------------------------------------------
# Integration Tests
# ---------------------------------------------------------------------------

# None. `@Check a GroveHost Machine Entry Point Py Module` makes room for no other
# `@Concept`: each one its code names, it is built from.


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

# The `@Machine` of the Scenario runs Ubuntu, whatever the tests themselves run on.
@pytest.fixture(autouse=True)
def on_ubuntu(monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setattr(operating_system_py_module, "this_system", lambda: "Ubuntu OS")


# Each check the report makes, in the order it makes them.
_CHECKS = ("caddy", "service", "main config", "site config folder", "caddy view", "service template", "service rule", "boot service", "grovehost-site reader")

# What `systemctl show` prints for a service that runs, and starts with the
# `@Machine`.
_SERVING = "LoadState=loaded\nActiveState=active\nUnitFileState=enabled"


# The `@Machine` Robin works on: the `@Orchard`, Caddy's folder, the folder `/` stands
# for and the home folder, with what each `@Command` prints. A test changes one of
# these and asks for the report.
@dataclass
class _Machine:
	home: Path
	orchard: Path
	config_folder: Path
	system_folder: Path
	# What a `@Command` prints, by its name. `None` is a `@Command` with no answer.
	answers: dict[str, str | None] = field(
		default_factory=lambda: {
			"caddy": "v2.11.9 h1:abc=",
			"systemctl": _SERVING,
		}
	)
	# Whether the boot service is turned on, as `systemctl show` gives it.
	boot_service_state: str = "enabled"
	# Each `@Command - Line` run, in order.
	ran: list[list[str]] = field(default_factory=list)

	@property
	def main_config(self) -> Path:
		return self.config_folder / "Caddyfile"

	@property
	def grovehost_machine_entry_point_site_config_folder(self) -> Path:
		return self.config_folder / "sites"

	def run(self, argv: Sequence[str], *, stdin: str | None = None) -> subprocess.CompletedProcess[str]:
		self.ran.append(list(argv))
		if list(argv[:3]) == ["systemctl", "show", "grovehost-site.service"]:
			return subprocess.CompletedProcess(list(argv), returncode=0, stdout=_SERVING, stderr="")
		if list(argv[:3]) == ["systemctl", "show", "grovehost-programs.service"]:
			return subprocess.CompletedProcess(list(argv), returncode=0, stdout=f"LoadState=loaded\nActiveState=inactive\nUnitFileState={self.boot_service_state}", stderr="")
		answer = self.answers[argv[0]]
		return subprocess.CompletedProcess(list(argv), returncode=1 if answer is None else 0, stdout=answer or "", stderr="")

	def report(self, *, address: str = "localhost") -> dict:
		return check_a_grovehost_machine_entry_point_py_module.entry_point_report(
			orchard=self.orchard,
			address=address,
			config_folder=self.config_folder,
			system_folder=self.system_folder,
			user="robin",
			run=self.run,
		)


# The `@Machine` as the Scenario tells it, with the entry point installed.
@pytest.fixture
def machine(tmp_path: Path) -> _Machine:
	home = tmp_path / "home/robin"
	orchard = home / "Orchard"
	config_folder = tmp_path / "etc/caddy"
	orchard.mkdir(parents=True)
	home.chmod(0o751)
	(config_folder / "sites").mkdir(parents=True)
	(config_folder / "sites/heirloom.root.caddy").write_text("http://localhost {\n}\n", encoding="utf-8")
	(config_folder / "Caddyfile").write_text(grovehost_machine_entry_point_py_module.main_config("localhost"), encoding="utf-8")
	system_folder = tmp_path / "system"
	for machine_file in grovehost_machine_entry_point_py_module.machine_files(orchard, user="robin", system_folder=system_folder):
		Path(machine_file["path"]).parent.mkdir(parents=True, exist_ok=True)
		Path(machine_file["path"]).write_text(machine_file["text"], encoding="utf-8")
	return _Machine(home=home, orchard=orchard, config_folder=config_folder, system_folder=system_folder)


# The same `@Orchard` on a Mac, as Robin's `@Agent` installed the entry point there:
# Homebrew gave Caddy, the main config is the one a Mac calls for, and launchd holds
# the LaunchAgent of Caddy, which runs.
def _move_to_a_mac(machine: _Machine, *, monkeypatch: pytest.MonkeyPatch) -> None:
	homebrew = machine.system_folder / "opt/homebrew"
	monkeypatch.setattr(operating_system_py_module, "this_system", lambda: "Mac OS")
	monkeypatch.setenv("HOME", str(machine.home))
	monkeypatch.setattr(shutil, "which", lambda command: str(homebrew / "bin" / command))
	(homebrew / "bin").mkdir(parents=True)
	(homebrew / "bin/caddy").write_text("", encoding="utf-8")
	machine.answers["launchctl"] = "gui/501/orchard-caddy = {\n\tstate = running\n}\n"
	machine.main_config.write_text(grovehost_machine_entry_point_py_module.main_config("localhost"), encoding="utf-8")
	for machine_file in grovehost_machine_entry_point_py_module.machine_files(machine.orchard, user="robin", system_folder=machine.system_folder):
		Path(machine_file["path"]).parent.mkdir(parents=True, exist_ok=True)
		Path(machine_file["path"]).write_text(machine_file["text"], encoding="utf-8")


# Where the install writes the file of a check, by the name of the check.
def _machine_file(machine: _Machine, *, name: str) -> Path:
	files = grovehost_machine_entry_point_py_module.machine_files(machine.orchard, user="robin", system_folder=machine.system_folder)
	return Path(next(machine_file["path"] for machine_file in files if machine_file["name"] == name))


# One check of a report, by its name.
def _check(report: dict, *, name: str) -> dict:
	return next(check for check in report["checks"] if check["name"] == name)


# The name of each check a report finds lacking.
def _lacking(report: dict) -> list[str]:
	return [check["name"] for check in report["checks"] if check["status"] == "lacking"]


# Each file and folder of the `@Machine`, with its mode and what it holds.
def _files(machine: _Machine) -> dict[str, tuple[int, bytes | None]]:
	return {
		str(path): (path.stat().st_mode, path.read_bytes() if path.is_file() else None)
		for folder in (machine.home, machine.config_folder, machine.system_folder)
		for path in sorted(folder.rglob("*"))
	}

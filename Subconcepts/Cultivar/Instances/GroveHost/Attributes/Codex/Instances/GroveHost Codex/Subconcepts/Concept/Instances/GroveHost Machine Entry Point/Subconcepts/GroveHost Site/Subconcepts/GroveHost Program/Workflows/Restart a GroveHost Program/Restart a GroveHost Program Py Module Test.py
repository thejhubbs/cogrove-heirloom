import json
import re
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

import pytest

import py_bootstrap

import grovehost_program_py_module
import operating_system_py_module
import operating_system_service_py_module
import orchard_py_module
import restart_a_grovehost_program_py_module
import restart_a_grovehost_program_py_script as restart_py_script


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# Robin keeps an `@Orchard` on their `@Machine - Local`: the `@Heirloom`, and two `@Grove`s
# planted from it, Guest Book and Sandbox. Guest Book runs a `@GroveHost Program`, and
# the sync lists it among those it runs. Sandbox runs none. Robin's `@Agent` changes the
# code the `@GroveHost Program` of Guest Book runs, and restarts it.
#
# The `@Machine` is plain folders under a temporary one. No test runs
# `systemctl`: Staging, at the foot of this file, says what each
# `@Command - Run` answers.


# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------

# The unit of Guest Book is restarted through the systemd of the `@Machine`, with
# no password asked, and runs.
def test_a_grovehost_program_is_restarted_on_request(machine: _Machine) -> None:
	assert machine.restart("Guest Book") == {
		"primary_grove": "Guest Book",
		"unit": _GUEST_BOOK,
		"running": True,
	}
	assert machine.ran == [
		["systemctl", "--no-ask-password", "restart", _GUEST_BOOK],
		["systemctl", "is-active", _GUEST_BOOK],
	]


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

# restart_grovehost_program
#
# Robin's `@Agent` restarts the `@GroveHost Program` of a `@Grove`...


def test_a_shared_name_never_restarts_the_first_copy(machine: _Machine) -> None:
	machine.sandbox.rename(machine.sandbox.with_name(machine.heirloom.name))
	with pytest.raises(ValueError, match="More than one"):
		machine.restart(machine.heirloom.name)
	assert machine.ran == []
	assert machine.restart("Subconcepts/Grove/Instances/Guest Book")["unit"] == _GUEST_BOOK


# ...But it names a `@Grove` the `@Orchard` does not hold.
def test_a_grove_the_orchard_does_not_hold_is_refused(machine: _Machine) -> None:
	with pytest.raises(ValueError, match="holds no `@Grove` named `Guestbook`: Heirloom Grove, Guest Book, Sandbox"):
		machine.restart("Guestbook")
	assert machine.ran == []


# ...But Sandbox runs no `@GroveHost Program`, so there is none to restart.
def test_a_grove_with_no_grovehost_program_is_refused(machine: _Machine) -> None:
	with pytest.raises(ValueError, match="Sandbox runs no `@GroveHost Program` to restart"):
		machine.restart("Sandbox")
	assert machine.ran == []


# ...But systemd does not restart the unit, and the refusal carries its word.
def test_a_restart_systemd_refuses_is_reported(machine: _Machine) -> None:
	machine.answers["restart"] = (1, "", f"Failed to restart {_GUEST_BOOK}: Unit is masked.\n")
	with pytest.raises(operating_system_py_module.OperatingSystemError, match=f"did not restart {re.escape(_GUEST_BOOK)}: Failed to restart"):
		machine.restart("Guest Book")


# ---------------------------------------------------------------------------
# Private Unit Tests
# ---------------------------------------------------------------------------

# None.


# ---------------------------------------------------------------------------
# Integration Tests
# ---------------------------------------------------------------------------

# Robin's `@Agent` is in `@AI Chat` in Guest Book, and runs
# `restart_a_grovehost_program_py_script` there...


# ...But each `@Py Script` of `@GroveHost` acts in the `@Heirloom` alone, so it
# refuses, and gives the `@Py CLI - Command - Line` that runs it in the `@Heirloom`,
# with each argument it was given.
def test_the_py_script_refuses_in_a_grove_inside_groves(
	groves: _Machine,
	monkeypatch: pytest.MonkeyPatch,
	capsys: pytest.CaptureFixture[str],
) -> None:
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", groves.guest_book)
	assert restart_py_script.main(["--primary-grove", "Guest Book"]) == 1
	refusal = json.loads(capsys.readouterr().out)["error"]
	assert "is another `@Grove` in this `@Orchard`" in refusal
	assert f'pycli -C "{groves.heirloom}" restart_a_grovehost_program_py_script --primary-grove \'Guest Book\'' in refusal


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

# The `@Machine` of the Scenario runs Ubuntu, whatever the tests themselves run on.
@pytest.fixture(autouse=True)
def on_ubuntu(monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setattr(operating_system_py_module, "this_system", lambda: "Ubuntu OS")


# The unit that runs the `@GroveHost Program` of Guest Book.
_GUEST_BOOK = "grovehost-program@Subconcepts-Grove-Instances-Guest\\x20Book.service"


# The `@Machine` Robin works on: the `@Orchard`, with what each `@Command - Run`
# of systemd answers, by its verb.
@dataclass
class _Machine:
	home: Path
	orchard: Path
	answers: dict[str, tuple[int, str, str]] = field(
		default_factory=lambda: {"restart": (0, "", ""), "is-active": (0, "active\n", "")}
	)
	# Each `@Command - Line` run, in order.
	ran: list[list[str]] = field(default_factory=list)

	@property
	def heirloom(self) -> Path:
		return orchard_py_module.heirloom_folder(self.orchard)

	@property
	def guest_book(self) -> Path:
		return orchard_py_module.groves_folder(self.orchard) / "Guest Book"

	@property
	def sandbox(self) -> Path:
		return orchard_py_module.groves_folder(self.orchard) / "Sandbox"

	def run(self, argv: Sequence[str], *, stdin: str | None = None) -> subprocess.CompletedProcess[str]:
		self.ran.append(list(argv))
		code, printed, said = self.answers[argv[-2]]
		return subprocess.CompletedProcess(list(argv), returncode=code, stdout=printed, stderr=said)

	def restart(self, grove: str) -> dict:
		return restart_a_grovehost_program_py_module.restart_grovehost_program(
			orchard=self.orchard, primary_grove=grove, run=self.run
		)


# The `@Machine` as the Scenario tells it: the sync has left Guest Book's
# `@GroveHost Program` running, and Sandbox has none.
@pytest.fixture
def machine(tmp_path: Path, stage_orchard) -> _Machine:
	home = tmp_path / "home/robin"
	staged = _Machine(home=home, orchard=home / "Orchard")
	stage_orchard(staged.orchard, ("Guest Book", "Sandbox"))
	operating_system_service_py_module.sync_services(
		grovehost_program_py_module.service_kind(staged.orchard),
		words={staged.guest_book: ["serve_guest_book_py_service", "--port", "18100"]},
		run=lambda argv, *, stdin=None: subprocess.CompletedProcess(list(argv), returncode=0, stdout="", stderr=""),
	)
	return staged


# The same `@Machine`, with each `@Grove` holding a `@Version Control Repository`, so a
# `@Py Script` can read where it runs.
@pytest.fixture
def groves(machine: _Machine, monkeypatch: pytest.MonkeyPatch) -> _Machine:
	for role in ("AUTHOR", "COMMITTER"):
		monkeypatch.setenv(f"GIT_{role}_NAME", "t")
		monkeypatch.setenv(f"GIT_{role}_EMAIL", "t@t")
	for grove in (machine.heirloom, machine.guest_book, machine.sandbox):
		for args in (("init", "-q"), ("add", "."), ("commit", "-q", "-m", "root")):
			subprocess.run(["git", "-C", str(grove), *args], capture_output=True, text=True, check=True)
	return machine

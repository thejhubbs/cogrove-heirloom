import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

import pytest

import py_bootstrap

import declare_a_grovehost_program_py_module
import declare_a_grovehost_program_py_script as declare_py_script
import grovehost_program_py_module
import artifact_history_py_module
import orchard_py_module


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# Robin keeps an `@Orchard` on their `@Machine - Local`: the `@Heirloom`, and two `@Grove`s
# planted from it, Guest Book and Sandbox. The `@GroveHost Site` of Guest Book takes
# what each `@Visitor` writes, so Robin's `@Agent` declares a `@GroveHost Program` for
# it, `serve_guest_book_py_service`. Sandbox comes to run one of its own later.
#
# Each test starts there, declares, and reads the port each `@Grove` was given.
#
# The `@Machine` is plain folders under a temporary one. No test tries a
# real port: Staging, at the foot of this file, says which ports are held.


# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------

# The `@GroveHost Program` of Guest Book is declared, and is given the first port.
# Nothing is started.
def test_a_first_grovehost_program_is_given_the_first_port(machine: _Machine) -> None:
	assert machine.declare("Guest Book") == {
		"primary_grove": "Guest Book",
		"declaration": str(_declaration(machine.guest_book)),
		"service": "serve_guest_book_py_service",
		"arguments": [],
		"port": 18100,
	}
	assert grovehost_program_py_module.declared_grovehost_program(machine.guest_book) == {
		"service": "serve_guest_book_py_service",
		"arguments": [],
		"port": 18100,
	}


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

# declare_grovehost_program
#
# Robin's `@Agent` declares the `@GroveHost Program` of a `@Grove`...


# ...and Sandbox, declared after Guest Book, is given the lowest port that no
# `@Grove` declares and nothing listens on: Guest Book holds 18100, and a
# tool of Robin's listens on 18101.
def test_a_grove_is_given_the_lowest_free_port(machine: _Machine) -> None:
	machine.declare("Guest Book")
	machine.listening.add(18101)
	assert machine.declare("Sandbox", service="serve_sandbox_py_service")["port"] == 18102


# ...and Guest Book, declared again with a new argument while its
# `@GroveHost Program` listens on its port, keeps that port.
def test_a_grove_declared_again_keeps_its_port(machine: _Machine) -> None:
	machine.declare("Guest Book")
	machine.listening.add(18100)
	assert machine.declare("Guest Book", arguments=["--book", "Guest Book"])["port"] == 18100


# ...and Sandbox, which Robin copied from Guest Book declaration and all,
# declares the port Guest Book holds. Declared again, it is given one of its own.
def test_a_grove_that_shares_its_port_is_given_another(machine: _Machine) -> None:
	machine.declare("Guest Book")
	grovehost_program_py_module.write_declaration(machine.sandbox, service="serve_sandbox_py_service", arguments=(), port=18100)
	assert machine.declare("Sandbox", service="serve_sandbox_py_service")["port"] == 18101


# ...But the `@Artifact History` of Guest Book cannot be read. Guest Book
# declares no port that keeps Sandbox from one, so Sandbox is declared all the
# same. Guest Book itself is refused before anything is written.
def test_a_grove_whose_private_history_cannot_be_read_stops_no_other(machine: _Machine) -> None:
	machine.declare("Guest Book")
	declaration = _declaration(machine.guest_book)
	written = declaration.read_bytes()
	_break_history(machine.guest_book)
	assert machine.declare("Sandbox", service="serve_sandbox_py_service")["port"] == 18100
	assert grovehost_program_py_module.declared_grovehost_program(machine.sandbox)["port"] == 18100
	with pytest.raises(RuntimeError, match="Could not read the separate history"):
		machine.declare("Guest Book", arguments=["--book", "Guest Book"])
	assert declaration.read_bytes() == written


# ...But the `@Agent` names a `@Grove` the `@Orchard` does not hold.
def test_a_shared_name_needs_a_path_before_writing_a_declaration(machine: _Machine) -> None:
	working = machine.sandbox.rename(machine.sandbox.with_name(machine.heirloom.name))
	with pytest.raises(ValueError, match="More than one"):
		machine.declare(machine.heirloom.name)
	assert not _declaration(machine.heirloom).exists()
	assert not _declaration(working).exists()
	assert machine.declare(working.relative_to(machine.orchard).as_posix())["declaration"] == str(_declaration(working))
	assert machine.declare(machine.heirloom.relative_to(machine.orchard).as_posix())["port"] == 18101


def test_a_grove_the_orchard_does_not_hold_is_refused(machine: _Machine) -> None:
	with pytest.raises(ValueError, match="holds no `@Grove` named `Guestbook`: Heirloom Grove, Guest Book, Sandbox"):
		machine.declare("Guestbook")


# ...But the service is given as its `@Concept - Name`, which `pycli` starts
# nothing under, and nothing is written.
def test_a_service_pycli_does_not_start_is_refused(machine: _Machine) -> None:
	with pytest.raises(ValueError, match="is no name `pycli` starts a service under"):
		machine.declare("Guest Book", service="Serve Guest Book")
	assert not _declaration(machine.guest_book).exists()


# ---------------------------------------------------------------------------
# Private Unit Tests
# ---------------------------------------------------------------------------

# None. `_listening` tries a real port, so no test calls it.


# ---------------------------------------------------------------------------
# Integration Tests
# ---------------------------------------------------------------------------

# Robin's `@Agent` is in `@AI Chat` in Guest Book, and runs
# `declare_a_grovehost_program_py_script` there...


# ...But each `@Py Script` of `@GroveHost` acts in the `@Heirloom` alone, so it
# refuses, gives the `@Py CLI - Command - Line` that runs it in the `@Heirloom` with
# each argument it was given, and writes nothing.
def test_the_py_script_refuses_in_a_grove_inside_groves(
	machine: _Machine,
	monkeypatch: pytest.MonkeyPatch,
	capsys: pytest.CaptureFixture[str],
) -> None:
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", machine.guest_book)
	assert declare_py_script.main(["--primary-grove", "Guest Book", "--service", "serve_guest_book_py_service"]) == 1
	refusal = json.loads(capsys.readouterr().out)["error"]
	assert "is another `@Grove` in this `@Orchard`" in refusal
	assert f'pycli -C "{machine.heirloom}" declare_a_grovehost_program_py_script --primary-grove \'Guest Book\' --service serve_guest_book_py_service' in refusal
	assert not _declaration(machine.guest_book).exists()


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

# Where a `@Grove` holds the declaration of its `@GroveHost Program`: the path it has in this
# `@Grove`.
_CONCEPT = Path(grovehost_program_py_module.__file__).resolve().parent.relative_to(py_bootstrap.GROVE_FOLDER_ROOT)


# Robin's `@Orchard`, with each port something on the `@Machine` listens on.
# A test adds a port, then declares.
@dataclass
class _Machine:
	orchard: Path
	listening: set[int] = field(default_factory=set)

	@property
	def heirloom(self) -> Path:
		return orchard_py_module.heirloom_folder(self.orchard)

	@property
	def guest_book(self) -> Path:
		return orchard_py_module.groves_folder(self.orchard) / "Guest Book"

	@property
	def sandbox(self) -> Path:
		return orchard_py_module.groves_folder(self.orchard) / "Sandbox"

	def declare(
		self,
		grove: str,
		*,
		service: str = "serve_guest_book_py_service",
		arguments: Sequence[str] = (),
	) -> dict:
		return declare_a_grovehost_program_py_module.declare_grovehost_program(
			orchard=self.orchard,
			primary_grove=grove,
			service=service,
			arguments=arguments,
			listening=lambda port: port in self.listening,
		)


# The `@Orchard` as the Scenario tells it, before any `@GroveHost Program` is declared.
@pytest.fixture
def machine(tmp_path: Path, stage_committed_orchard) -> _Machine:
	staged = _Machine(orchard=tmp_path / "home/robin/Orchard")
	stage_committed_orchard(staged.orchard, ("Guest Book", "Sandbox"))
	return staged


def _declaration(grove: Path) -> Path:
	return grove / _CONCEPT / "Artifacts/GroveHost Program Artifact/GroveHost Program Artifact.mdai"


# The `@Artifact History` of a `@Grove`, left naming a commit it does not hold.
def _break_history(grove: Path) -> None:
	history = artifact_history_py_module.history_folder(root=grove)
	branch = (history / "HEAD").read_text(encoding="utf-8").removeprefix("ref: ").strip()
	(history / branch).write_text("1" * 40 + "\n", encoding="utf-8")


def test_another_grove_uses_only_the_committed_port(machine: _Machine) -> None:
	machine.declare("Guest Book")
	declaration = _declaration(machine.guest_book)
	draft = declaration.read_text(encoding="utf-8").replace("18100", "18125")
	declaration.write_text(draft, encoding="utf-8")
	assert machine.declare("Sandbox")["port"] == 18101
	with pytest.raises(RuntimeError, match="GroveHost Program Artifact.mdai"):
		machine.declare("Guest Book")
	assert declaration.read_text(encoding="utf-8") == draft
	assert artifact_history_py_module.snapshot(root=machine.heirloom).paths() == []


def test_a_failed_private_save_leaves_no_declaration_behind(machine: _Machine, monkeypatch: pytest.MonkeyPatch) -> None:
	def fail(*args, **kwargs):
		raise RuntimeError("failed to commit")

	monkeypatch.setattr(artifact_history_py_module, "commit_paths", fail)
	with pytest.raises(RuntimeError, match="GroveHost Program Artifact.mdai.*failed to commit"):
		machine.declare("Guest Book")
	assert not _declaration(machine.guest_book).exists()
	assert grovehost_program_py_module.declared_grovehost_program(machine.guest_book) is None

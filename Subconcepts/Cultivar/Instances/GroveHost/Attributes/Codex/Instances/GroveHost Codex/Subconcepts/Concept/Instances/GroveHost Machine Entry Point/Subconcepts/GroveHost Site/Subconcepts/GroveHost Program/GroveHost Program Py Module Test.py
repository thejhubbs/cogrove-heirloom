import asyncio
import fcntl
import json
import sys
import tempfile
import venv
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

import pytest

import py_bootstrap

import dependency_py_module
import grovehost_program_py_module
import artifact_history_py_module
import orchard_py_module
import py_py_module
import version_control_py_module


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# Robin keeps an `@Orchard` on their `@Machine - Local`: the `@Heirloom`, and two `@Grove`s
# planted from it, Guest Book and Sandbox. The `@GroveHost Site` of Guest Book takes
# what each `@Visitor` writes, so the `@Grove` runs a `@GroveHost Program`,
# `serve_guest_book_py_service`, on port 18100. Sandbox runs none yet.
#
# Each test starts there, and writes a declaration or reads one back. The
# `@Machine` is plain folders under a temporary one.


# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------

# The `@GroveHost Program` of Guest Book is declared, and reads back as it was
# declared.
def test_a_declared_grovehost_program_reads_back(machine: _Machine) -> None:
	machine.write("Guest Book")
	assert grovehost_program_py_module.declared_grovehost_program(machine.guest_book) == {
		"service": "serve_guest_book_py_service",
		"arguments": [],
		"port": 18100,
	}


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

# write_declaration
#
# The `@GroveHost Program` of Guest Book is declared...


# ...and its declaration holds the service and the port, as the template
# shapes it.
def test_a_declaration_holds_the_service_and_the_port(machine: _Machine) -> None:
	assert machine.write("Guest Book") == _declaration(machine.guest_book)
	assert _declaration(machine.guest_book).read_text(encoding="utf-8") == (
		"# GroveHost Program Artifact\n\n---\n\n<!-- mdai-no-lint concept-reference -->\n\n---\n\n"
		"## Service\n\nserve_guest_book_py_service\n\n---\n\n## Port\n\n18100\n"
	)


#     ...And each word its service is started with is on a line of its own,
#        and reads back as it was written, a space or a percent sign in it
#        among the rest.
def test_each_argument_is_declared_on_a_line_of_its_own(machine: _Machine) -> None:
	machine.write("Guest Book", arguments=["--book", "Guest Book", "--fill", "50%"])
	assert "\n## Arguments\n\n--book\nGuest Book\n--fill\n50%\n" in _declaration(machine.guest_book).read_text(encoding="utf-8")
	assert grovehost_program_py_module.declared_grovehost_program(machine.guest_book) == {
		"service": "serve_guest_book_py_service",
		"arguments": ["--book", "Guest Book", "--fill", "50%"],
		"port": 18100,
	}


# ...But what it declares could not be read back as it was meant, and nothing
# is written.
#
#     ...Because the service is given as its `@Concept - Name`.
#     ...Because an argument holds a line break, which would split it in two.
@pytest.mark.parametrize(
	("service", "arguments", "reason"),
	[
		("Serve Guest Book", [], "is no name `pycli` starts a service under"),
		("grovehost_program_py_service", [], "cannot serve itself"),
		("serve_guest_book_py_service", ["--socket=/tmp/book"], "supplies the private socket"),
		("serve_guest_book_py_service", ["--book", "Guest\nBook"], "holds a line break, which would split it in two"),
	],
)
def test_a_declaration_that_would_be_misread_is_refused(
	machine: _Machine, service: str, arguments: list[str], reason: str
) -> None:
	with pytest.raises(ValueError, match=reason):
		machine.write("Guest Book", service=service, arguments=arguments)
	assert not _declaration(machine.guest_book).exists()


# declared_grovehost_program
#
# The sync reads what a `@Grove` declares of its `@GroveHost Program`...


# ...and Sandbox, which holds no declaration, declares none.
def test_a_grove_with_no_declaration_declares_no_grovehost_program(machine: _Machine) -> None:
	assert grovehost_program_py_module.declared_grovehost_program(machine.sandbox) is None


#     ...And a stub, as a set up leaves one, declares none either.
def test_a_stub_declares_no_grovehost_program(machine: _Machine) -> None:
	_write(machine.sandbox, text="# GroveHost Program Artifact\n\n---\n")
	assert grovehost_program_py_module.declared_grovehost_program(machine.sandbox) is None


# ...But Robin changed Guest Book's declaration outside `@Declare a GroveHost Program`.
#
#     ...Because they wrote the service as its `@Concept - Name`.
#     ...Because they wrote port 80, which a `@GroveHost Program` never holds.
#     ...Because they wrote the port in words.
@pytest.mark.parametrize(
	("service", "port", "reason"),
	[
		("Serve Guest Book", "18100", "is no name `pycli` starts a service under"),
		("serve_guest_book_py_service", "80", "gives `80` as its port"),
		("serve_guest_book_py_service", "the first one", "gives `the first one` as its port"),
	],
)
def test_a_declaration_changed_outside_declare_a_grovehost_program_is_turned_back(
	machine: _Machine, service: str, port: str, reason: str
) -> None:
	_write(
		machine.guest_book,
		text=f"# GroveHost Program Artifact\n\n---\n\n## Service\n\n{service}\n\n---\n\n## Port\n\n{port}\n",
	)
	with pytest.raises(ValueError, match=reason):
		grovehost_program_py_module.declared_grovehost_program(machine.guest_book)


# ...But the declaration is no text at all.
def test_a_declaration_that_cannot_be_read_is_turned_back(machine: _Machine) -> None:
	_declaration(machine.guest_book).parent.mkdir(parents=True)
	_declaration(machine.guest_book).write_bytes(b"\xff\xfe\x00")
	rel = _declaration(machine.guest_book).relative_to(machine.guest_book).as_posix()
	artifact_history_py_module.commit_paths([rel], root=machine.guest_book, message="Break the declaration")
	with pytest.raises(ValueError, match="the declaration of its `@GroveHost Program` cannot be read"):
		grovehost_program_py_module.declared_grovehost_program(machine.guest_book)


# service_kind, service_words
#
# The sync asks what the `@GroveHost Program` of Guest Book is started with...


# ...and it is started on the `@Grove`'s own Python, with the service, each
# argument whole, then the port.
def test_the_words_of_a_grovehost_program(machine: _Machine) -> None:
	machine.write("Guest Book", arguments=["--book", "Guest Book"])
	declared = grovehost_program_py_module.declared_grovehost_program(machine.guest_book)
	assert declared is not None
	assert grovehost_program_py_module.service_kind(machine.orchard).command == (".venv/bin/python", "-I", ".venv/bin/pycli_launcher.py")
	assert grovehost_program_py_module.service_words(declared) == [
		"grovehost_program_py_service", "--service", "serve_guest_book_py_service",
		"--arguments", '["--book", "Guest Book"]', "--port", "18100",
	]


# serve
#
# The `@Operating System` starts the `@GroveHost Program` of Guest Book...


# ...and hears that an install asks for its turn. The install waits until it has stopped.
def test_an_install_waits_until_the_program_has_stopped(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch, installed_packages,
) -> None:
	async def install_meanwhile(*, changing: Callable[[], bool], **kwargs) -> None:
		with (tmp_path / ".cache/packages-changing").open("a") as notice:
			fcntl.flock(notice, fcntl.LOCK_EX)
			assert changing()
		with dependency_py_module.changing_packages(tmp_path):
			pass

	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", tmp_path)
	monkeypatch.setattr(dependency_py_module, "_CHANGE_SECONDS", 0)
	monkeypatch.setattr(grovehost_program_py_module, "_listen", install_meanwhile)
	with pytest.raises(dependency_py_module.DependencyError, match="still in use"):
		grovehost_program_py_module.serve(service="serve_guest_book_py_service", arguments=[], port=18100)


# ---------------------------------------------------------------------------
# Private Unit Tests
# ---------------------------------------------------------------------------

# None.


# ---------------------------------------------------------------------------
# Integration Tests
# ---------------------------------------------------------------------------

# Robin saves a new Guest Book while a visitor is still writing. Only a
# commit puts it into service. Even a late import by the old server has to
# find the old text. Each reply names both the server and the text it read.
def test_each_request_keeps_its_server_and_its_code_through_a_commit(test_grove: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	venv.EnvBuilder(symlinks=True).create(test_grove / ".venv")
	with tempfile.TemporaryDirectory() as folder:
		asyncio.run(_across_a_commit(test_grove, folder=Path(folder), patch=monkeypatch))
	assert not any((test_grove / ".cache/pycli").iterdir())


# A visitor stops reading halfway down a long page, and its server does not listen when asked
# to stop. An install still gets its turn, with nothing left running.
def test_an_unfinished_reply_holds_up_no_change_of_packages(monkeypatch: pytest.MonkeyPatch) -> None:
	started: list[asyncio.subprocess.Process] = []

	async def start(*, path: Path, **kwargs) -> asyncio.subprocess.Process:
		started.append(await asyncio.create_subprocess_exec(sys.executable, "-c", _LONG_PAGE, str(path)))
		return started[0]

	async def stop_reading(folder: Path) -> None:
		change = asyncio.Event()
		_, listener = await _open_listener(folder, changing=change.is_set, patch=monkeypatch)
		reader, writer = await asyncio.open_unix_connection(folder / "listener")
		try:
			writer.write(b"O")
			assert await reader.readexactly(1) == b"!"
			change.set()
			await asyncio.wait_for(listener, timeout=10)
			assert started[0].returncode is not None
		finally:
			writer.close()

	monkeypatch.setattr(grovehost_program_py_module, "STOP_SECONDS", 0.1)
	monkeypatch.setattr(grovehost_program_py_module, "_start", start)
	with tempfile.TemporaryDirectory() as folder:
		asyncio.run(stop_reading(Path(folder)))


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

# Where a `@Grove` holds the declaration of its `@GroveHost Program`: the path it has in this
# `@Grove`.
_CONCEPT = Path(grovehost_program_py_module.__file__).resolve().parent.relative_to(py_bootstrap.GROVE_FOLDER_ROOT)


# The `@Orchard` Robin works in. A test writes a declaration in one of its `@Grove`s.
@dataclass
class _Machine:
	orchard: Path

	@property
	def heirloom(self) -> Path:
		return orchard_py_module.heirloom_folder(self.orchard)

	@property
	def guest_book(self) -> Path:
		return orchard_py_module.groves_folder(self.orchard) / "Guest Book"

	@property
	def sandbox(self) -> Path:
		return orchard_py_module.groves_folder(self.orchard) / "Sandbox"

	# The declaration of the `@Grove` named `grove`, as `@Declare a GroveHost Program` writes it.
	def write(
		self,
		grove: str,
		*,
		service: str = "serve_guest_book_py_service",
		arguments: Sequence[str] = (),
		port: int = 18100,
	) -> Path:
		return grovehost_program_py_module.write_declaration(orchard_py_module.groves_folder(self.orchard) / grove, service=service, arguments=arguments, port=port)


# The `@Machine` as the Scenario tells it, before any `@GroveHost Program` is declared.
@pytest.fixture
def machine(tmp_path: Path, stage_committed_orchard) -> _Machine:
	staged = _Machine(orchard=tmp_path / "home/robin/Orchard")
	stage_committed_orchard(staged.orchard, ("Guest Book", "Sandbox"))
	return staged


def _declaration(grove: Path) -> Path:
	return grove / _CONCEPT / "Artifacts/GroveHost Program Artifact/GroveHost Program Artifact.mdai"


# The declaration of a `@Grove`, written outside `@Declare a GroveHost Program` with `text` as its whole content.
def _write(grove: Path, *, text: str) -> None:
	path = _declaration(grove)
	path.parent.mkdir(parents=True, exist_ok=True)
	path.write_text(text, encoding="utf-8")
	artifact_history_py_module.commit_paths([path.relative_to(grove).as_posix()], root=grove, message="Set up a program")

# A test service that waits for the last byte before it reads the title.
_GUEST_BOOK = """import asyncio, json, os, sys
import py_bootstrap

async def reply(reader, writer):
	await reader.readexactly(1)
	writer.write(b"!")
	await writer.drain()
	await reader.readexactly(1)
	title = (py_bootstrap.CODE_FOLDER / "title.txt").read_text()
	writer.write(json.dumps(["LETTER", title, py_bootstrap.CALL_COMMIT, os.getpid()]).encode())
	await writer.drain()
	writer.close()

async def main():
	assert sys.argv[1:4] == ["--book", "Guest Book", "--socket"]
	server = await asyncio.start_unix_server(reply, sys.argv[4])
	async with server:
		await server.serve_forever()

asyncio.run(main())
"""


# A server that writes one long page and stays, even when asked to stop.
_LONG_PAGE = """import signal, socket, sys, time
signal.signal(signal.SIGTERM, signal.SIG_IGN)
server = socket.socket(socket.AF_UNIX)
server.bind(sys.argv[1])
server.listen()
visitor, _ = server.accept()
try:
	visitor.sendall(b"!" * 20_000_000)
finally:
	time.sleep(60)
"""


# Give the real listener a private socket and leave the signals of the test
# process alone.
async def _open_listener(
	folder: Path, *, changing: Callable[[], bool], patch: pytest.MonkeyPatch,
) -> tuple[asyncio.Server, asyncio.Task[None]]:
	loop = asyncio.get_running_loop()
	opened = loop.create_future()

	async def listen(receive, *args):
		server = await asyncio.start_unix_server(receive, folder / "listener")
		opened.set_result(server)
		return server

	patch.setattr(asyncio, "start_server", listen)
	patch.setattr(loop, "add_signal_handler", lambda *args: None)
	listener = asyncio.create_task(grovehost_program_py_module._listen(
		service="serve_guest_book_py_service", arguments=["--book", "Guest Book"], port=18100, changing=changing,
	))
	return await opened, listener


async def _across_a_commit(root: Path, *, folder: Path, patch: pytest.MonkeyPatch) -> None:
	book = root / "Subconcepts/Cultivar/Instances/GroveHost/Serve Guest Book"
	book.mkdir()
	(book / "Serve Guest Book Py Service Wrapper.mdai").write_text(
		"# Serve Guest Book Py Service Wrapper\n\nReply with a title.\n", encoding="utf-8",
	)

	def save(letter: str) -> None:
		(book / "Serve Guest Book Py Service.py").write_text(_GUEST_BOOK.replace("LETTER", letter), encoding="utf-8")
		(root / "title.txt").write_text(letter, encoding="utf-8")

	def commit() -> str:
		return version_control_py_module.commit_paths(
			[book.relative_to(root).as_posix(), "title.txt"], message="Set the title", root=root,
		)

	save("A")
	before = commit()
	address = folder / "listener"
	change = asyncio.Event()

	async def ask() -> list:
		reader, writer = await asyncio.open_unix_connection(address)
		try:
			writer.write(b"OK")
			assert await reader.readexactly(1) == b"!"
			return json.loads(await reader.read())
		finally:
			writer.close()

	server, listener = await _open_listener(folder, changing=change.is_set, patch=patch)
	try:
		async with asyncio.timeout(30):
			first = await ask()
			assert first[:3] == ["A", "A", before]
			save("B")
			assert await ask() == first
			reader, writer = await asyncio.open_unix_connection(address)
			try:
				writer.write(b"O")
				assert await reader.readexactly(1) == b"!"
				after = commit()
				changed, other = await asyncio.gather(ask(), ask())
				assert changed == other
				assert changed[:3] == ["B", "B", after]
				assert changed[3] != first[3]

				# A commit made while a server starts is for the next request.
				save("C")
				chosen = commit()
				locked_versions = py_py_module.locked_versions

				def commit_meanwhile(commit_read: str) -> dict[str, str]:
					save("D")
					commit()
					return locked_versions(commit_read)

				with patch.context() as during:
					during.setattr(py_py_module, "locked_versions", commit_meanwhile)
					assert (await ask())[:3] == ["C", "C", chosen]

				# A working Grove can commit a new choice before installing it.
				# Saving the old lock over it cannot bring this route back.
				lock = root / "requirements.lock"
				installed = lock.read_text()
				lock.write_text(installed + "guestbook==2.0\n")
				version_control_py_module.commit_paths([lock.name], message="Choose a new package", root=root)
				lock.write_text(installed)
				read, send = await asyncio.open_unix_connection(address)
				try:
					send.write(b"OK")
					assert (await read.readline()).startswith(b"HTTP/1.1 503")
				finally:
					send.close()
				# The installer can ask the listener to stop. The first
				# request must still be able to finish on its original server.
				change.set()
				while server.is_serving():
					await asyncio.sleep(0.01)
				assert not listener.done()
				writer.write(b"K")
				assert json.loads(await reader.read()) == first
			finally:
				writer.close()
	finally:
		change.set()
		await asyncio.wait_for(listener, timeout=10)

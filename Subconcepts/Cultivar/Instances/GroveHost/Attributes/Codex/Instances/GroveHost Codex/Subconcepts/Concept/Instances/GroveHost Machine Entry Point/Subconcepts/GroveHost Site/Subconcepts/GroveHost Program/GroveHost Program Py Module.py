import asyncio
import contextlib
import json
import re
import signal
import sys
import tempfile
from collections.abc import AsyncIterator, Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

import py_bootstrap

import artifact_history_py_module
import install_dependencies_py_module
import mdai_file_py_module
import operating_system_service_py_module
import py_lib_py_module
import version_control_py_module


_ARTIFACT = "GroveHost Program Artifact"
_SERVICE_MDAI_BODY_SECTION = "Service"
_ARGUMENTS_MDAI_BODY_SECTION = "Arguments"
_PORT_MDAI_BODY_SECTION = "Port"

_PAST_LAST_PORT = 65536
# Below this a port takes root, which a `@GroveHost Program` never has.
_FIRST_OPEN_PORT = 1024

_SERVICE_NAME = re.compile(r"[a-z0-9_]+_py_service")
# Each word is written on a line of its own, so a line break would split it.
_LINE_BREAKS = frozenset("\n\r")


# ---------------------------------------------------------------------------
# Declaration
# ---------------------------------------------------------------------------

def _declaration_path(grove: Path) -> Path:
	# Each `@Grove` holds the declaration where this `@Grove` holds this `@Concept`.
	concept = py_bootstrap.code_path(__file__).parent
	return grove / concept / py_lib_py_module.ARTIFACTS_COLLECTOR / _ARTIFACT / f"{_ARTIFACT}.mdai"


def _hold_to_declaration(*, service: str, arguments: Sequence[str]) -> None:
	if service == "grovehost_program_py_service":
		raise ValueError("the program listener cannot serve itself")
	if not _SERVICE_NAME.fullmatch(service):
		raise ValueError(f"its service `{service}` is no name `pycli` starts a service under")
	for argument in arguments:
		if argument.partition("=")[0] == "--socket":
			raise ValueError("the program listener supplies the private socket")
		if _LINE_BREAKS.intersection(argument):
			raise ValueError(f"its argument {argument!r} holds a line break, which would split it in two")


def declared_grovehost_program(grove: Path) -> dict | None:
	path = _declaration_path(grove)
	try:
		text = artifact_history_py_module.snapshot(root=grove).read_text(path.relative_to(grove).as_posix())
		if text is None:
			return None
		document = mdai_file_py_module.MdaiFile.from_text(text)
		mdai_body_sections = {
			name: document.get_mdai_heading(name, required=False)
			for name in (_SERVICE_MDAI_BODY_SECTION, _ARGUMENTS_MDAI_BODY_SECTION, _PORT_MDAI_BODY_SECTION)
		}
	# An `@Artifact History` that cannot be read raises `RuntimeError`. Only this
	# `@Grove` is affected, and every other `@Grove` is read as usual.
	except (OSError, ValueError, RuntimeError, mdai_file_py_module.MdaiError) as exc:
		raise ValueError(f"the declaration of its `@GroveHost Program` cannot be read: {exc}") from None
	texts = {name: (mdai_body_section.mdai_heading_body_text.strip() if mdai_body_section is not None else "") for name, mdai_body_section in mdai_body_sections.items()}
	service = texts[_SERVICE_MDAI_BODY_SECTION]
	# A stub is the `@Mdai File Title` alone, and declares no `@GroveHost Program`.
	if not service:
		return None
	arguments = [line.strip() for line in texts[_ARGUMENTS_MDAI_BODY_SECTION].splitlines() if line.strip()]
	_hold_to_declaration(service=service, arguments=arguments)
	written = texts[_PORT_MDAI_BODY_SECTION]
	if not written.isdecimal() or not _FIRST_OPEN_PORT <= int(written) < _PAST_LAST_PORT:
		raise ValueError(f"the declaration of its `@GroveHost Program` gives `{written}` as its port, which is no port a `@GroveHost Program` takes")
	return {"service": service, "arguments": arguments, "port": int(written)}


def _declaration_text(*, service: str, arguments: Sequence[str], port: int) -> str:
	mdai_body_sections = [f"\n## {_SERVICE_MDAI_BODY_SECTION}\n\n{service}\n"]
	if arguments:
		mdai_body_sections.append(f"\n## {_ARGUMENTS_MDAI_BODY_SECTION}\n\n" + "\n".join(arguments) + "\n")
	mdai_body_sections.append(f"\n## {_PORT_MDAI_BODY_SECTION}\n\n{port}\n")
	# A declaration names a service that any `@Cultivar` may hold, and the directive
	# keeps that name from reading as a use of that `@Cultivar` by `@GroveHost`.
	directive = mdai_file_py_module.NO_LINT_CONCEPT_REFERENCE_DIRECTIVE
	return f"# {_ARTIFACT}\n\n---\n\n{directive}\n\n---\n" + "\n---\n".join(mdai_body_sections)


def write_declaration(grove: Path, *, service: str, arguments: Sequence[str], port: int) -> Path:
	_hold_to_declaration(service=service, arguments=arguments)
	path = _declaration_path(grove)
	rel = path.relative_to(grove).as_posix()
	text = _declaration_text(service=service, arguments=arguments, port=port)
	artifact_history_py_module.save_changes(
		{rel: text.encode("utf-8")}, message="Declare a GroveHost Program",
		root=grove, expected=artifact_history_py_module.snapshot(root=grove),
	)
	return path


# ---------------------------------------------------------------------------
# Unit
# ---------------------------------------------------------------------------

def service_kind(orchard: Path) -> operating_system_service_py_module.ServiceKind:
	return operating_system_service_py_module.ServiceKind(
		name="grovehost-program",
		title="GroveHost Program",
		orchard=orchard,
		command=(".venv/bin/python", "-I", ".venv/bin/pycli_launcher.py"),
	)


def service_words(grovehost_program: dict) -> list[str]:
	return [
		"grovehost_program_py_service",
		"--service", grovehost_program["service"],
		"--arguments", json.dumps(grovehost_program["arguments"]),
		"--port", str(grovehost_program["port"]),
	]


# ---------------------------------------------------------------------------
# One Port, One Commit per Request
# ---------------------------------------------------------------------------

_START_SECONDS = 8
_STOP_SECONDS = 10
_UNAVAILABLE = b"HTTP/1.1 503 Service Unavailable\r\nConnection: close\r\nContent-Length: 0\r\n\r\n"


async def _start(
	*, service: str, arguments: Sequence[str], commit: str, path: Path, versions: dict[str, str],
) -> asyncio.subprocess.Process:
	# A working Grove can commit a new lock without going through a sync.
	if await asyncio.to_thread(install_dependencies_py_module.python_versions, commit) != versions:
		raise RuntimeError(f"{commit} needs different Python packages. Run pycli install_dependencies_py_script.")
	# The request has already chosen. Under `@Py CLI - Before Installation`
	# take that id through the launcher, entry, service and all its imports.
	launcher = await asyncio.to_thread(version_control_py_module.file_bytes_at, "pycli_launcher.py", commit=commit)
	if launcher.split(b"\n", 1)[0].rstrip(b"\r") != b"# Grove Python launcher 1":
		raise RuntimeError(f"Unrecognized launcher in {commit}")
	return await asyncio.create_subprocess_exec(
		sys.executable, "-I", "-c", launcher, "--from-clone", commit, service, *arguments, "--socket", str(path),
		cwd=py_bootstrap.GROVE_FOLDER_ROOT, stdin=asyncio.subprocess.DEVNULL, start_new_session=True,
	)


@dataclass
class _Server:
	path: Path
	start: asyncio.Task[asyncio.subprocess.Process]
	requests: int = 0
	failed: bool = False
	answered: bool = False

	async def connect(self) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
		try:
			async with asyncio.timeout(_START_SECONDS):
				process = await asyncio.shield(self.start)
				while process.returncode is None:
					try:
						connection = await asyncio.open_unix_connection(self.path)
						self.answered = True
						return connection
					except (FileNotFoundError, ConnectionRefusedError):
						await asyncio.sleep(0.02)
				raise RuntimeError(f"Service exited with status {process.returncode}")
		except (OSError, RuntimeError, ValueError):
			self.failed = True
			raise

	async def stop(self) -> None:
		try:
			process = await self.start
			if process.returncode is None:
				process.terminate()
				try:
					await asyncio.wait_for(process.wait(), timeout=_STOP_SECONDS)
				except TimeoutError:
					# The launcher stops its whole call and removes the code.
					process.send_signal(signal.SIGALRM)
					await process.wait()
		except (OSError, RuntimeError, ValueError):
			# No process was started, or it already stopped.
			pass
		finally:
			self.path.unlink(missing_ok=True)


async def _copy(source: asyncio.StreamReader, *, target: asyncio.StreamWriter) -> None:
	while chunk := await source.read(65536):
		target.write(chunk)
		await target.drain()
	target.write_eof()


async def _relay(
	first: bytes, *, incoming: asyncio.StreamReader, outgoing: asyncio.StreamWriter,
	reader: asyncio.StreamReader, writer: asyncio.StreamWriter,
) -> None:
	# Caddy sends one request on this connection. Stream both ways, including
	# an early refusal of a body the service will never need to read.
	async def send_request() -> None:
		try:
			writer.write(first)
			await writer.drain()
			await _copy(incoming, target=writer)
		except OSError:
			# A lost sender must not leave the server waiting for the body.
			writer.close()

	upload = asyncio.create_task(send_request())
	try:
		await _copy(reader, target=outgoing)
	finally:
		upload.cancel()
		await asyncio.gather(upload, return_exceptions=True)
		writer.close()


class _Listener:
	def __init__(self, folder: Path, *, service: str, arguments: Sequence[str]) -> None:
		self.folder = folder
		self.service = service
		self.arguments = arguments
		self._versions = install_dependencies_py_module.python_versions(py_lib_py_module.CommittedFiles().commit)
		self._servers: dict[str, _Server] = {}
		self._current: str | None = None
		self._next = 0
		self._stopping: set[asyncio.Task[None]] = set()

	def _retire(self, commit: str, *, server: _Server) -> None:
		if not server.failed and (server.requests or commit == self._current):
			return
		# Other callers may still be learning that this server is gone.
		# Only the last one cleans up, and leaves any replacement alone.
		if self._servers.get(commit) is server:
			del self._servers[commit]
		if server.requests:
			return
		task = asyncio.create_task(server.stop())
		self._stopping.add(task)
		task.add_done_callback(self._stopping.discard)

	@contextlib.asynccontextmanager
	async def _take(self, commit: str) -> AsyncIterator[_Server]:
		# Selection and reservation share one turn of the event loop. Even
		# requests that arrive while the service starts share the same start.
		if commit not in self._servers:
			self._next += 1
			path = self.folder / f"{self._next}.sock"
			start = _start(service=self.service, arguments=self.arguments, commit=commit, path=path, versions=self._versions)
			self._servers[commit] = _Server(path, asyncio.create_task(start))
		server = self._servers[commit]
		server.requests += 1
		try:
			yield server
		finally:
			server.requests -= 1
			self._retire(commit, server=server)

	async def answer(self, incoming: asyncio.StreamReader, *, outgoing: asyncio.StreamWriter) -> None:
		try:
			first = await asyncio.wait_for(incoming.read(65536), timeout=_START_SECONDS)
			if not first:
				return
			commit = version_control_py_module.current_commit()
			previous, self._current = self._current, commit
			if previous is not None and previous in self._servers:
				self._retire(previous, server=self._servers[previous])
			for attempt in range(2):
				async with self._take(commit) as selected:
					try:
						reader, writer = await selected.connect()
					except (OSError, RuntimeError, ValueError):
						# A server that used to answer may have exited. No bytes
						# went out, so start it again at the very same commit.
						if attempt or not selected.answered:
							raise
						continue
					try:
						await _relay(first, incoming=incoming, outgoing=outgoing, reader=reader, writer=writer)
					except (OSError, RuntimeError):
						# A write may already have happened. Never send it again
						# or append an error to a response already underway.
						pass
					return
		except (OSError, RuntimeError, ValueError) as exc:
			print(f"Cannot serve {self.service}: {exc}", file=sys.stderr)
			outgoing.write(_UNAVAILABLE)
		finally:
			outgoing.close()

	async def close(self) -> None:
		self._current = None
		for commit, server in list(self._servers.items()):
			self._retire(commit, server=server)
		await asyncio.gather(*self._stopping)


async def _listen(*, service: str, arguments: Sequence[str], port: int, changing: Callable[[], bool]) -> None:
	stop = asyncio.Event()
	loop = asyncio.get_running_loop()
	for signum in (signal.SIGTERM, signal.SIGINT):
		loop.add_signal_handler(signum, stop.set)
	with tempfile.TemporaryDirectory(prefix="grovehost-") as directory:
		listener = _Listener(Path(directory), service=service, arguments=arguments)
		requests: set[asyncio.Task[None]] = set()

		def accept(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
			task = asyncio.create_task(listener.answer(reader, outgoing=writer))
			requests.add(task)
			task.add_done_callback(requests.discard)

		server = await asyncio.start_server(accept, "127.0.0.1", port)
		try:
			while not changing() and not stop.is_set():
				with contextlib.suppress(TimeoutError):
					await asyncio.wait_for(stop.wait(), timeout=0.2)
		finally:
			server.close()
			if requests:
				# An install can wait or give up. Only a stop from the
				# operating system puts a deadline on an accepted request.
				_, left = await asyncio.wait(requests, timeout=_STOP_SECONDS if stop.is_set() else None)
				for task in left:
					task.cancel()
				await asyncio.gather(*left, return_exceptions=True)
			await server.wait_closed()
			await listener.close()


def serve(*, service: str, arguments: Sequence[str], port: int) -> None:
	_hold_to_declaration(service=service, arguments=arguments)
	if not _FIRST_OPEN_PORT <= port < _PAST_LAST_PORT:
		raise ValueError("Expected an assigned port of at least 1024")
	with install_dependencies_py_module.using_packages(py_bootstrap.GROVE_FOLDER_ROOT, packages="python") as changing:
		asyncio.run(_listen(service=service, arguments=arguments, port=port, changing=changing))

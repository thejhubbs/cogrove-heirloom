import asyncio
import hashlib
import json
import mimetypes
import os
import re
import signal
import socket
import tempfile
import urllib.parse
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path

import py_bootstrap

import env_file_py_module
import install_dependencies_py_module
import grovehost_machine_entry_point_py_module
import grovehost_program_py_module
import artifact_history_py_module
import mdai_file_py_module
import operating_system_service_py_module
import orchard_py_module
import py_lib_py_module
import py_py_module
import version_control_py_module


_ARTIFACT = "GroveHost Site Artifact"
_FOLDER_MDAI_BODY_SECTION = "Folder"
_PASSWORD_MDAI_BODY_SECTION = "Password Asked"
_PAGE_FOLDER = "Assets"

_ENV_FILE = ".env"
_PASSWORD_KEY = "GROVEHOST_SITE_PASSWORD"

_LOCALHOST = "localhost"
# Where the sync writes, in the `@Heirloom`, each `@Grove` it found with its address.
_LIST_FILE = ".cache/grovehost-sites.json"
# A path is written between double quotes, where each of these is Caddy's own.
_CADDY_OWN = frozenset('"\\{}\n\r')


class _NotServed(Exception):
	pass


@dataclass(frozen=True)
class GroveHostSiteRecord:
	grove: Path
	name: str
	hostname: str | None = None
	address: str | None = None
	folder: Path | None = None
	page_source: str | None = field(default=None, repr=False)
	asked: bool = False
	# Held until it is hashed, and shown nowhere.
	password: str | None = field(default=None, repr=False)
	reason: str | None = None
	# What the `@Grove` declares of its `@GroveHost Program`, and why that `@GroveHost Program` is not run.
	grovehost_program: dict | None = None
	grovehost_program_reason: str | None = None

	@property
	def runs_grovehost_program(self) -> bool:
		return self.reason is None and self.grovehost_program is not None and self.grovehost_program_reason is None

	def entry(self) -> dict:
		return {
			"grove": self.grove.name,
			"root": str(self.grove),
			"address": self.address,
			"served": self.reason is None,
			"reason": self.reason,
			"folder": None if self.folder is None else str(self.folder),
			"password": self.asked,
			"service": None if self.grovehost_program is None else self.grovehost_program["service"],
			"port": None if self.grovehost_program is None else self.grovehost_program["port"],
			"grovehost_program_reason": self.grovehost_program_reason,
		}


# ---------------------------------------------------------------------------
# Declaration
# ---------------------------------------------------------------------------

def _concept_path() -> Path:
	# This `@Concept`, as a path from the `@Grove` `@Folder - Root`. Each `@Grove`
	# holds its declaration where the `@Heirloom` does.
	return py_bootstrap.code_path(__file__).parent


def _declaration(grove: Path, *, commit: str | None = None) -> tuple[str, bool, str | None]:
	path = grove / _concept_path() / py_lib_py_module.ARTIFACTS_COLLECTOR / _ARTIFACT / f"{_ARTIFACT}.mdai"
	try:
		settings = artifact_history_py_module.snapshot(root=grove, commit=commit)
		text = settings.read_text(path.relative_to(grove).as_posix())
		if text is None:
			return "", False, None
		document = mdai_file_py_module.MdaiFile.from_text(text)
		folder = document.get_mdai_heading(_FOLDER_MDAI_BODY_SECTION, required=False)
		asked = document.get_mdai_heading(_PASSWORD_MDAI_BODY_SECTION, required=False) is not None
	# An `@Artifact History` that cannot be read raises `RuntimeError`. Only this
	# `@Grove` is affected, and every other `@Grove` is read as usual.
	except (OSError, ValueError, RuntimeError, mdai_file_py_module.MdaiError) as exc:
		raise _NotServed(f"its declaration cannot be read: {exc}") from None
	return (folder.mdai_heading_body_text if folder is not None else ""), asked, settings.commit


def _declared_folder(text: str, *, grove: Path) -> Path:
	# The path belongs to a commit. Resolving it on disk would follow a
	# saved link, even when no such link exists in that commit.
	folder = Path(os.path.abspath(grove / text))
	if folder == grove or not folder.is_relative_to(grove):
		raise _NotServed(f"its folder `{text}` is not inside the `@Grove` and below its root")
	hidden = next((part for part in folder.parts if part.startswith(".")), None)
	if hidden is not None:
		raise _NotServed(
			f"the path of its folder holds the dot-folder `{hidden}`, which hides every file in it: {folder}"
		)
	if _CADDY_OWN.intersection(str(folder)):
		raise _NotServed(f"its folder holds a quote, a brace, a backslash or a line break: {folder}")
	return folder


@dataclass(frozen=True)
class _Folder:
	grove: Path
	folder: Path
	commit: str
	files: dict[str, str | None]

	def resolve(self, name: str) -> str | None:
		# Expand each link before the next "..". A target can name a
		# directory, another link or a file that is absent in this commit.
		pending = deque(name.split("/"))
		parts: list[str] = []
		hidden = False
		links = 0
		while pending:
			part = pending.popleft()
			if part in ("", "."):
				continue
			if part == "..":
				if not parts:
					raise ValueError("outside the folder")
				parts.pop()
				continue
			hidden |= part.startswith(".")
			parts.append(part)
			target = self.files.get("/".join(parts))
			if target is not None:
				links += 1
				if links > 40:
					raise ValueError("too many symbolic links")
				parts.pop()
				if target.startswith("/"):
					parts.clear()
					target = Path(target).relative_to(self.folder).as_posix()
				pending.extendleft(reversed(target.split("/")))
		return None if hidden else "/".join(parts)


def _committed_folder(folder: Path, *, grove: Path, commit: str) -> _Folder:
	path = folder.relative_to(grove).as_posix()
	files = version_control_py_module.folder_at(path, commit=commit, root=grove)
	if not files:
		raise _NotServed(f"its folder `{path}` is no folder")
	chosen = _Folder(grove=grove, folder=folder, commit=commit, files=files)
	for name, target in files.items():
		if target is not None:
			try:
				chosen.resolve(name)
			except ValueError as exc:
				raise _NotServed(f"its folder `{path}` holds a link that leaves it: {name}") from exc
	return chosen


def _current_commit(grove: Path) -> str:
	# A missing repository must never send the read into the surrounding
	# `@Orchard`. A `@Work Grove` has no repository directory of its own.
	if grove.is_symlink() or (grove / ".git").is_symlink() or not (grove / ".git").is_dir():
		raise _NotServed(f"{grove} has no repository of its own")
	return version_control_py_module.current_commit(root=grove)


def _current_folder(text: str, *, grove: Path) -> _Folder:
	folder = _declared_folder(text, grove=grove)
	try:
		commit = _current_commit(grove)
		return _committed_folder(folder, grove=grove, commit=commit)
	except (RuntimeError, OSError, ValueError) as exc:
		raise _NotServed(f"cannot read its committed folder `{text}`: {exc}") from None


def _password(grove: Path) -> str:
	try:
		written = env_file_py_module.read_env(grove / _ENV_FILE).get(_PASSWORD_KEY, "")
	except (OSError, ValueError) as exc:
		# What the file holds stays out of the reason.
		raise _NotServed(f"its {_ENV_FILE} cannot be read ({type(exc).__name__})") from None
	if not written:
		raise _NotServed(f"it asks for a password, and its {_ENV_FILE} holds none under `{_PASSWORD_KEY}`")
	return written


# ---------------------------------------------------------------------------
# `@GroveHost Site`
# ---------------------------------------------------------------------------

def _grovehost_site(grove: Path, *, address: str, page: Path, heirloom: Path) -> GroveHostSiteRecord:
	name = py_lib_py_module.url_name_from_concept(grove.name)
	if not py_lib_py_module.is_hostname_label(name):
		return GroveHostSiteRecord(grove=grove, name=name, reason=f"its name makes no hostname: `{name}`")
	hostname = address if grove == heirloom else f"{name}.{address}"
	grovehost_site = GroveHostSiteRecord(
		grove=grove,
		name=name,
		hostname=hostname,
		address=grovehost_machine_entry_point_py_module.site_address(hostname, address=address),
	)
	try:
		grovehost_site = replace(grovehost_site, grovehost_program=grovehost_program_py_module.declared_grovehost_program(grove))
	except ValueError as exc:
		grovehost_site = replace(grovehost_site, grovehost_program_reason=str(exc))
	try:
		text, asked, private = _declaration(grove)
		grovehost_site = replace(grovehost_site, asked=asked)
		source = grove if text else heirloom
		folder = _current_folder(text or page.relative_to(heirloom).as_posix(), grove=source).folder
		return replace(
			grovehost_site, folder=folder, password=_password(grove) if asked else None,
			page_source=_source(grove, heirloom=heirloom, declaration=private if text else None),
		)
	except _NotServed as exc:
		return replace(grovehost_site, reason=str(exc))


@artifact_history_py_module.one_snapshot()
def grovehost_site_records(*, orchard: Path, address: str) -> list[GroveHostSiteRecord]:
	groves = orchard_py_module.orchard_groves(orchard)
	heirloom = orchard_py_module.heirloom_folder(orchard)
	page = heirloom / _concept_path() / _PAGE_FOLDER
	grovehost_sites = [_grovehost_site(grove, address=address, page=page, heirloom=heirloom) for grove in groves]
	# A hostname belongs to one `@Grove`, so one that two `@Grove`s make
	# serves neither.
	listed: list[GroveHostSiteRecord] = []
	for grovehost_site in grovehost_sites:
		others = [
			other.grove.name
			for other in grovehost_sites
			if other is not grovehost_site and grovehost_site.hostname is not None and other.hostname == grovehost_site.hostname
		]
		if others:
			grovehost_site = replace(
				grovehost_site,
				folder=None,
				password=None,
				reason=f"it shares the hostname `{grovehost_site.hostname}` with {', '.join(others)}",
			)
		# A port belongs to one `@Grove` too, so one that two `@Grove`s
		# declare runs neither.
		sharing = [
			other.grove.name
			for other in grovehost_sites
			if other is not grovehost_site
			and grovehost_site.grovehost_program is not None
			and other.grovehost_program is not None
			and other.grovehost_program["port"] == grovehost_site.grovehost_program["port"]
		]
		if sharing:
			grovehost_site = replace(
				grovehost_site,
				grovehost_program_reason=f"it shares the port {grovehost_site.grovehost_program['port']} with {', '.join(sharing)}",
			)
		listed.append(grovehost_site)
	return listed


def grovehost_sites(*, orchard: Path, address: str) -> list[dict]:
	return [grovehost_site.entry() for grovehost_site in grovehost_site_records(orchard=orchard, address=address)]


# ---------------------------------------------------------------------------
# The list of each `@Grove`
# ---------------------------------------------------------------------------

def write_grovehost_site_list(*, orchard: Path, groves: list[dict]) -> Path:
	path = orchard_py_module.heirloom_folder(orchard) / _LIST_FILE
	text = json.dumps([{"grove": grove["grove"], "address": grove["address"]} for grove in groves], indent="\t") + "\n"
	path.parent.mkdir(parents=True, exist_ok=True)
	# Written beside its place, then moved, so no reader finds half of it.
	new = path.with_name(f"{path.name}.new")
	new.write_text(text, encoding="utf-8")
	new.replace(path)
	return path


def listed_grovehost_sites(*, root: Path | None = None) -> list[dict]:
	path = Path(root or py_bootstrap.GROVE_FOLDER_ROOT) / _LIST_FILE
	try:
		return json.loads(path.read_text(encoding="utf-8"))
	except FileNotFoundError:
		raise ValueError(
			f"{path.parent.parent} holds no list of the `@Grove`s of its `@Orchard`. "
			"`@Sync a GroveHost Machine Entry Point` writes it in the `@Heirloom` each time it serves them."
		) from None


# ---------------------------------------------------------------------------
# A request
# ---------------------------------------------------------------------------

# Only the entry point names a source. The visitor supplies a path within
# that source. A declaration and the code it selects change independently.
_PLACEHOLDER = "placeholder"
_SOURCE_HEADER = "X-GroveHost-Source"


def _source(grove: Path, *, heirloom: Path, declaration: str | None) -> str:
	if declaration is None:
		return _PLACEHOLDER
	# A name alone would not distinguish the two copies of the `@Heirloom`.
	place = "root" if grove == heirloom else os.fsencode(grove.name).hex()
	return f"{place}.{declaration}"


def _request_folder(orchard: Path, *, source: str) -> _Folder:
	heirloom = orchard_py_module.heirloom_folder(orchard)
	if source == _PLACEHOLDER:
		return _current_folder((_concept_path() / _PAGE_FOLDER).as_posix(), grove=heirloom)
	place, _, private = source.partition(".")
	if not re.fullmatch("[0-9a-f]{40}|[0-9a-f]{64}", private):
		raise _NotServed("unknown declaration")
	grove = heirloom
	if place != "root":
		name = os.fsdecode(bytes.fromhex(place))
		if name in ("", ".", "..") or Path(name).name != name:
			raise _NotServed("unknown folder")
		grove = orchard_py_module.groves_folder(orchard) / name
	# Select the shared commit once, before opening even the declaration.
	commit = _current_commit(grove)
	text, _, _ = _declaration(grove, commit=private)
	if not text:
		raise _NotServed("no folder declared")
	return _committed_folder(_declared_folder(text, grove=grove), grove=grove, commit=commit)


class _Directory(Exception):
	pass


def _page(orchard: Path, *, source: str, path: str) -> tuple[str, bytes] | None:
	chosen = _request_folder(orchard, source=source)
	# Only a name found in the selected tree ever reaches the file read.
	# The caller cannot supply a path to open on disk.
	if any(part.startswith(".") for part in path.split("/")):
		return None
	name = chosen.resolve(path)
	if name is None:
		return None
	directory = not name or name not in chosen.files
	if directory:
		name = chosen.resolve(f"{name}/index.html")
	elif path.endswith("/"):
		return None
	if name is None or name not in chosen.files or chosen.files[name] is not None:
		return None
	if directory and not path.endswith("/"):
		raise _Directory
	rel = chosen.folder.relative_to(chosen.grove) / name
	content = version_control_py_module.file_bytes_at(rel.as_posix(), commit=chosen.commit, root=chosen.grove)
	return name, content


def placeholder(orchard: Path) -> tuple[str, bytes]:
	try:
		page = _page(orchard, source=_PLACEHOLDER, path="/")
	except _NotServed as exc:
		raise ValueError(f"The placeholder is unavailable: {exc}") from None
	if page is None:
		raise ValueError("The placeholder has no committed index.html")
	return _PLACEHOLDER, page[1]


def _app(orchard: Path):
	from starlette.datastructures import Headers
	from starlette.responses import FileResponse, Response

	async def answer(scope, receive, send):
		if scope["method"] not in {"GET", "HEAD"}:
			return await Response(status_code=405, headers={"Allow": "GET, HEAD"})(scope, receive, send)
		headers = Headers(scope=scope)
		try:
			page = await asyncio.to_thread(
				_page, orchard, source=headers.get(_SOURCE_HEADER, ""), path=scope["path"],
			)
		except _Directory:
			# Give relative references in the index the directory as their base.
			location = "/" + urllib.parse.quote(scope["path"].lstrip("/")) + "/"
			if scope["query_string"]:
				location += "?" + scope["query_string"].decode("latin-1")
			return await Response(status_code=308, headers={"Location": location})(scope, receive, send)
		except (_NotServed, OSError, ValueError, RuntimeError):
			# A changed or unreadable tree cannot fall back to an older page.
			return await Response(status_code=404)(scope, receive, send)
		if page is None:
			return await Response(status_code=404)(scope, receive, send)
		name, data = page
		etag = '"' + hashlib.sha256(data).hexdigest() + '"'
		tags = [tag.strip().removeprefix("W/") for tag in headers.get("if-none-match", "").split(",")]
		if etag in tags or "*" in tags:
			return await Response(status_code=304, headers={"ETag": etag})(scope, receive, send)
		media_type = mimetypes.guess_file_type(name)[0] or "application/octet-stream"
		fields = {"ETag": etag, "Accept-Ranges": "bytes"}
		if "range" not in headers or headers.get("if-range", etag) != etag:
			fields["Content-Length"] = str(len(data))
			body = b"" if scope["method"] == "HEAD" else data
			return await Response(body, media_type=media_type, headers=fields)(scope, receive, send)
		# Let the same HTTP library handle single and multipart ranges.
		with tempfile.NamedTemporaryFile() as file:
			await asyncio.to_thread(file.write, data)
			await asyncio.to_thread(file.flush)
			answer = FileResponse(file.name, media_type=media_type, headers=fields, stat_result=os.fstat(file.fileno()))
			del answer.headers["last-modified"]
			return await answer(scope, receive, send)

	return answer


def _stop(signum, frame) -> None:
	raise SystemExit(0)


def serve() -> None:
	entry = grovehost_machine_entry_point_py_module
	orchard = entry.heirloom_orchard(py_cli_command="grovehost_site_py_service")
	with install_dependencies_py_module.using_packages(packages=py_py_module.PACKAGES) as changing:
		asyncio.run(_read_pages(orchard, changing=changing))


async def _read_pages(orchard: Path, *, changing: Callable[[], bool]) -> None:
	import fcntl

	import uvicorn

	entry = grovehost_machine_entry_point_py_module
	path = orchard_py_module.heirloom_folder(orchard) / entry.SITE_SOCKET
	# Keep one listener. Only its successor may remove a socket left by a crash.
	with path.with_suffix(".lock").open("a") as lock, socket.socket(socket.AF_UNIX) as listener:
		fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
		if path.is_socket():
			path.unlink()
		listener.bind(str(path))
		try:
			# On systemd the reader runs with Caddy's group. On launchd
			# both ends run under the same account.
			path.chmod(operating_system_service_py_module.reader_socket_mode())
			config = uvicorn.Config(_app(orchard), access_log=False, lifespan="off", ws="none", proxy_headers=False)
			# Uvicorn raises the stop signal again after the last request.
			# Let Python finish the cleanup before this process goes away.
			previous = signal.signal(signal.SIGTERM, _stop)
			try:
				server = uvicorn.Server(config)
				task = asyncio.create_task(server.serve(sockets=[listener]))
				while not task.done() and not changing():
					await asyncio.wait({task}, timeout=0.2)
				server.should_exit = True
				await task
			finally:
				signal.signal(signal.SIGTERM, previous)
		finally:
			path.unlink(missing_ok=True)

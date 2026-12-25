import http.client
import socket
import subprocess
import tempfile
import time
import urllib.parse
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import check_a_grovehost_machine_entry_point_py_module
import grovehost_machine_entry_point_py_module
import grovehost_program_py_module
import grovehost_site_py_module
import operating_system_service_py_module
import orchard_py_module
import py_lib_py_module


_LOCALHOST = "localhost"
# Where Caddy answers on the `@Machine` itself.
_LOOPBACK = "127.0.0.1"
_GROVEHOST_MACHINE_ENTRY_POINT_SITE_CONFIG_SUFFIX = ".caddy"
# The service's account reads each `@GroveHost Machine Entry Point - Site Config`, and is not the account of `@The User`.
_GROVEHOST_MACHINE_ENTRY_POINT_SITE_CONFIG_MODE = 0o644

_ASK_SECONDS = 10
# Give the reader and each listener time to start, including after an install.
_PORT_ASKS = 20
_PORT_ASK_SECONDS = 0.5


# ---------------------------------------------------------------------------
# `@Machine`
# ---------------------------------------------------------------------------

def _ask(url: str, *, host: str | None = None) -> int | None:
	parts = urllib.parse.urlsplit(url)
	connect = http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection
	connection = connect(parts.netloc, timeout=_ASK_SECONDS)
	try:
		connection.request("GET", "/", headers={"Host": host} if host else {})
		return connection.getresponse().status
	except (OSError, http.client.HTTPException):
		return None
	finally:
		connection.close()


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

def _reader(orchard: Path, *, source: str) -> list[str]:
	# Only Caddy selects the declaration. Replace even a caller's own
	# copies of the header, and keep the password at the entry point.
	path = orchard_py_module.heirloom_folder(orchard) / grovehost_machine_entry_point_py_module.SITE_SOCKET
	return [
		f'reverse_proxy "unix/{path}" {{',
		"\theader_up -Authorization",
		f"\theader_up X-GroveHost-Source {source}",
		"}",
	]


def _grovehost_machine_entry_point_site_config(
	grovehost_site: grovehost_site_py_module.GroveHostSiteRecord,
	*,
	orchard: Path,
	local: bool,
	run: Callable[..., subprocess.CompletedProcess[str]],
) -> str | None:
	# Where the `@GroveHost Machine Entry Point - Address` is `localhost`, the
	# `@GroveHost Machine Entry Point - Site Config` opens `http://`, so Caddy makes no
	# certificate for its hostname.
	lines = [f"{'http://' if local else ''}{grovehost_site.hostname} {{"]
	if grovehost_site.password is not None:
		# The password reaches Caddy on its standard input, so no list of
		# processes holds it.
		result = run(["caddy", "hash-password"], stdin=f"{grovehost_site.password}\n")
		hashed = result.stdout.split()
		if result.returncode != 0 or len(hashed) != 1:
			return None
		lines += ["\tbasic_auth {", f"\t\t{grovehost_site.name} {hashed[0]}", "\t}"]
	if grovehost_site.page_source is None:
		raise ValueError(f"Missing page source for {grovehost_site.hostname}")
	serve = _reader(orchard, source=grovehost_site.page_source)
	if grovehost_site.runs_grovehost_program:
		# The password stands ahead of both, so it is asked of the `@GroveHost Program` too.
		# Only this hop needs a fresh connection per request. A visitor can
		# still use the same connection to Caddy across a commit.
		lines += [
			"\thandle /api/* {",
			f"\t\treverse_proxy 127.0.0.1:{grovehost_site.grovehost_program['port']} {{",
			"\t\t\ttransport http {", "\t\t\t\tkeepalive off", "\t\t\t}", "\t\t}", "\t}",
		]
		lines += ["\thandle {", *(f"\t\t{line}" for line in serve), "\t}"]
	else:
		lines += [f"\t{line}" for line in serve]
	lines.append("}")
	return "\n".join(lines) + "\n"


def _refusal(
	files: dict[str, str],
	*,
	address: str,
	main_config: Path,
	grovehost_machine_entry_point_site_config_folder: Path,
	run: Callable[..., subprocess.CompletedProcess[str]],
) -> str | None:
	with tempfile.TemporaryDirectory(prefix="sync-grovehost-sites-") as staging:
		staged = Path(staging) / main_config.name
		staged.write_text(grovehost_machine_entry_point_py_module.main_config(address), encoding="utf-8")
		(staged.parent / grovehost_machine_entry_point_site_config_folder.name).mkdir()
		for name, text in files.items():
			(staged.parent / grovehost_machine_entry_point_site_config_folder.name / name).write_text(text, encoding="utf-8")
		result = run(["caddy", "validate", "--config", str(staged)])
	return None if result.returncode == 0 else py_lib_py_module.last_line(result)


def _matches(port: int, *, expected: bytes) -> bool:
	connection = http.client.HTTPConnection(_LOOPBACK, port, timeout=_ASK_SECONDS)
	try:
		connection.request("GET", "/")
		response = connection.getresponse()
		return response.status == 200 and response.read(len(expected) + 1) == expected
	except (OSError, http.client.HTTPException):
		return False
	finally:
		connection.close()


def _check_reader(
	*, orchard: Path, main_config: Path, sites: Path, run: Callable[..., subprocess.CompletedProcess[str]], wait: Callable[[float], None]
) -> None:
	# A service can be running before it opens its socket. The account of
	# Caddy has its own view, so only a request through Caddy proves access.
	source, expected = grovehost_site_py_module.placeholder(orchard)
	with socket.socket() as available:
		available.bind((_LOOPBACK, 0))
		port = available.getsockname()[1]
	probe = [
		f"http://{_LOOPBACK}:{port} {{",
		f"\tbind {_LOOPBACK}",
		*(f"\t{line}" for line in _reader(orchard, source=source)),
		"}",
	]
	# Keep every existing address. The caller reloads the ordinary config
	# on either outcome, removing the temporary address.
	with tempfile.TemporaryDirectory(prefix="grovehost-reader-") as staging:
		staged = Path(staging) / main_config.name
		(staged.parent / sites.name).symlink_to(sites.resolve(), target_is_directory=True)
		staged.write_text(main_config.read_text(encoding="utf-8") + "\n".join(probe) + "\n", encoding="utf-8")
		result = run(["caddy", "reload", "--config", str(staged)])
		if result.returncode:
			raise ValueError(f"Caddy could not check the page reader: {py_lib_py_module.last_line(result)}")
		for attempt in range(_PORT_ASKS):
			if attempt:
				wait(_PORT_ASK_SECONDS)
			if _matches(port, expected=expected):
				return
	raise ValueError("Caddy could not read the committed placeholder through the page reader. Check the reader and its socket.")


def _land(files: dict[str, str], *, grovehost_machine_entry_point_site_config_folder: Path) -> tuple[list[str], list[str]]:
	written: list[str] = []
	for name, text in sorted(files.items()):
		path = grovehost_machine_entry_point_site_config_folder / name
		if path.is_file() and path.read_bytes() == text.encode("utf-8"):
			continue
		# Each `@GroveHost Machine Entry Point - Site Config` is written beside its place under a
		# name Caddy does not import, then moved, so Caddy never reads half of one.
		new = grovehost_machine_entry_point_site_config_folder / f"{name}.new"
		new.write_text(text, encoding="utf-8")
		new.chmod(_GROVEHOST_MACHINE_ENTRY_POINT_SITE_CONFIG_MODE)
		new.replace(path)
		written.append(name)
	removed = [path.name for path in sorted(grovehost_machine_entry_point_site_config_folder.glob(f"*{_GROVEHOST_MACHINE_ENTRY_POINT_SITE_CONFIG_SUFFIX}")) if path.name not in files]
	for name in removed:
		(grovehost_machine_entry_point_site_config_folder / name).unlink()
	return written, removed


# ---------------------------------------------------------------------------
# Sync
# ---------------------------------------------------------------------------

def sync_grovehost_machine_entry_point(
	*,
	orchard: Path,
	address: str,
	config_folder: Path | None = None,
	system_folder: Path | None = None,
	user: str | None = None,
	run: Callable[..., subprocess.CompletedProcess[str]] | None = None,
	ask: Callable[..., int | None] | None = None,
	wait: Callable[[float], None] | None = None,
) -> dict:
	run = run or py_lib_py_module.run_command_line
	ask = ask or _ask
	wait = wait or time.sleep
	entry_point = check_a_grovehost_machine_entry_point_py_module.entry_point_report(
		orchard=orchard,
		address=address,
		config_folder=config_folder,
		system_folder=system_folder,
		user=user,
		run=run,
	)
	if not entry_point["ok"]:
		lacking = [check["name"] for check in entry_point["checks"] if check["status"] != "ok"]
		# The last machine file starts the page reader. It can be between
		# starts after an install. Caddy must still get the actual page below.
		machine_files = entry_point["machine_files"]
		reader = machine_files[-1] if machine_files else None
		if reader and lacking == [reader["name"]] and Path(reader["path"]).is_file():
			for _ in range(1, _PORT_ASKS):
				wait(_PORT_ASK_SECONDS)
				if operating_system_service_py_module.install_file_lacks(reader, run=run) is None:
					lacking.clear()
					break
		if lacking:
			raise ValueError(
				f"{orchard} has no entry point, since its `@Machine` lacks: {', '.join(lacking)}. "
				"`@Install a GroveHost Machine Entry Point` puts it there, and `@Sync a GroveHost Machine Entry Point` runs after it."
			)
	main_config = Path(entry_point["main_config_path"])
	grovehost_machine_entry_point_site_config_folder = Path(entry_point["grovehost_machine_entry_point_site_config_folder"])
	local = address == _LOCALHOST

	grovehost_sites: list[grovehost_site_py_module.GroveHostSiteRecord] = []
	files: dict[str, str] = {}
	for grovehost_site in grovehost_site_py_module.grovehost_site_records(orchard=orchard, address=address):
		if grovehost_site.reason is None:
			text = _grovehost_machine_entry_point_site_config(grovehost_site, orchard=orchard, local=local, run=run)
			if text is None:
				grovehost_site = replace(grovehost_site, folder=None, password=None, reason="Caddy gave no hash of its password")
			else:
				# No ordinary hostname label contains a dot, even when the
				# working copy has the same name as the `@Heirloom`.
				stem = "heirloom.root" if grovehost_site.hostname == address else grovehost_site.name
				files[f"{stem}{_GROVEHOST_MACHINE_ENTRY_POINT_SITE_CONFIG_SUFFIX}"] = text
		grovehost_sites.append(grovehost_site)

	written: list[str] = []
	removed: list[str] = []
	kind = grovehost_program_py_module.service_kind(orchard)
	units: dict | None = None
	refusal = _refusal(files, address=address, main_config=main_config, grovehost_machine_entry_point_site_config_folder=grovehost_machine_entry_point_site_config_folder, run=run)
	if refusal is not None:
		ok = False
		detail = f"Caddy refused a new `@GroveHost Machine Entry Point - Site Config`, and {grovehost_machine_entry_point_site_config_folder} is as it was: {refusal}"
	else:
		try:
			if files:
				_check_reader(orchard=orchard, main_config=main_config, sites=grovehost_machine_entry_point_site_config_folder, run=run, wait=wait)
			written, removed = _land(files, grovehost_machine_entry_point_site_config_folder=grovehost_machine_entry_point_site_config_folder)
		finally:
			reload = run(["caddy", "reload", "--config", str(main_config)])
		ok = reload.returncode == 0
		detail = (
			f"{len(files)} `@GroveHost Machine Entry Point - Site Config`(s) in {grovehost_machine_entry_point_site_config_folder}, and Caddy reloaded"
			if ok
			else f"{len(files)} `@GroveHost Machine Entry Point - Site Config`(s) in {grovehost_machine_entry_point_site_config_folder}, and Caddy did not reload: {py_lib_py_module.last_line(reload)}"
		)
		# Each `@GroveHost Program` follows once each `@GroveHost Machine Entry Point - Site Config` has landed.
		units = operating_system_service_py_module.sync_services(
			kind,
			words={
				grovehost_site.grove: grovehost_program_py_module.service_words(grovehost_site.grovehost_program)
				for grovehost_site in grovehost_sites
				if grovehost_site.runs_grovehost_program
			},
			run=run,
		)

	groves: list[dict] = []
	for grovehost_site in grovehost_sites:
		status = None
		if grovehost_site.reason is None:
			# At `localhost` the name is sent as the host, so no name has to resolve.
			local_url = f"{grovehost_machine_entry_point_py_module.site_address(_LOOPBACK, address=address)}/"
			status = ask(local_url, host=grovehost_site.hostname) if local else ask(f"{grovehost_site.address}/", host=None)
		# A `@Grove` that asks for a password answers by asking for it.
		answered = grovehost_site.reason is None and status == (401 if grovehost_site.asked else 200)
		entry = {**grovehost_site.entry(), "status": status, "answered": answered, "unit": None, "running": False, "port_answered": False}
		if grovehost_site.runs_grovehost_program and units is not None:
			name = operating_system_service_py_module.service_name(kind, grove=grovehost_site.grove)
			entry["unit"] = name
			# A listener can restart for new packages even when its words
			# stayed the same. Give it time to open the port before deciding
			# whether it needs a restart. A 503 is a reply from the listener.
			started = name in (*units["started"], *units["restarted"])
			until = time.monotonic() + _ASK_SECONDS
			for attempt in range(_PORT_ASKS):
				if attempt:
					wait(_PORT_ASK_SECONDS)
				reply = ask(f"http://127.0.0.1:{grovehost_site.grovehost_program['port']}/", host=None)
				if reply not in (None, 503):
					entry["port_answered"] = True
					break
				if reply == 503 and not started:
					break
				if time.monotonic() + _PORT_ASK_SECONDS >= until:
					break
			entry["running"] = operating_system_service_py_module.service_runs(kind, grove=grovehost_site.grove, run=run)
		groves.append(entry)
	if refusal is None:
		grovehost_site_py_module.write_grovehost_site_list(orchard=orchard, groves=groves)
	return {
		"ok": ok,
		"detail": detail,
		"orchard": str(orchard),
		"address": address,
		"grovehost_machine_entry_point_site_config_folder": str(grovehost_machine_entry_point_site_config_folder),
		"written": written,
		"removed": removed,
		"units": units,
		"groves": groves,
	}

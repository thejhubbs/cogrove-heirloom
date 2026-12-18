import re
import string
import subprocess
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

import operating_system_py_module
import orchard_py_module
import py_lib_py_module

_Run = Callable[..., subprocess.CompletedProcess[str]]


@dataclass(frozen=True)
class ServiceKind:
	name: str
	title: str
	orchard: Path
	command: tuple[str, ...]


# ---------------------------------------------------------------------------
# What is kept in the `@Grove`s, the same on every `@Operating System`
# ---------------------------------------------------------------------------

def _words_file(kind: ServiceKind) -> str:
	# In a `@Grove`, each word its service is started with, one on each line.
	return f".cache/{kind.name}"


def _list_path(kind: ServiceKind) -> Path:
	# In the `@Heirloom`, the key of each service the last sync left running.
	return orchard_py_module.heirloom_folder(kind.orchard) / f".cache/{kind.name}s"


def _listed(kind: ServiceKind) -> list[str]:
	path = _list_path(kind)
	if not path.is_file():
		return []
	return [line for line in path.read_text(encoding="utf-8").splitlines() if line]


def _land(path: Path, *, text: str) -> bool:
	# Written beside its place, then moved, so no reader finds half of it.
	if path.is_file() and path.read_bytes() == text.encode("utf-8"):
		return False
	path.parent.mkdir(parents=True, exist_ok=True)
	new = path.with_name(f"{path.name}.new")
	new.write_text(text, encoding="utf-8")
	new.replace(path)
	return True


# ---------------------------------------------------------------------------
# systemd
# ---------------------------------------------------------------------------

# systemd reads each of these as its own in a path, between double quotes as well.
_UNIT_OWN = frozenset('%$"\\:\n\r')
# systemd keeps each of these as it is in the name of an instance, and escapes
# every other byte.
_INSTANCE_KEPT = frozenset(string.ascii_letters + string.digits + ":_.")
# A name an account of the `@Machine` can have, which a rule and a unit hold as it is.
_USER_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*")
_UNIT_FOLDER = "etc/systemd/system"
# polkit reads its rules from here as well as from `/etc/polkit-1/rules.d`, and
# here every account reads them, so a check compares the rule with no root.
_RULE_FOLDER = "usr/share/polkit-1/rules.d"
# A unit whose file holds this is turned on to start with the `@Machine`.
_TURNED_ON = "\n[Install]\n"


def _unit_path(orchard: Path) -> str:
	if _UNIT_OWN.intersection(str(orchard)):
		raise ValueError(
			"the path of the `@Orchard` holds a percent sign, a dollar sign, a double quote, "
			f"a backslash, a colon or a line break, which systemd reads as its own: {orchard}"
		)
	return str(orchard)


def _user_name(user: str) -> str:
	if not _USER_NAME.fullmatch(user):
		raise ValueError(f"`{user}` is no name an account of the `@Machine` has")
	return user


def _escaped(text: str) -> str:
	# As `systemd-escape` escapes a name with no `--path`, which the template
	# undoes through `%I`.
	escaped = []
	for index, byte in enumerate(text.encode("utf-8")):
		character = chr(byte)
		if character == "/":
			escaped.append("-")
		elif character in _INSTANCE_KEPT and not (index == 0 and character == "."):
			escaped.append(character)
		else:
			escaped.append(f"\\x{byte:02x}")
	return "".join(escaped)


class _Systemd:
	@staticmethod
	def key(kind: ServiceKind, *, grove: Path) -> str:
		return _escaped(grove.relative_to(kind.orchard).as_posix())

	@staticmethod
	def name(kind: ServiceKind, *, key: str) -> str:
		return f"{kind.name}@{key}.service"

	@staticmethod
	def _tell(verb: str, *, name: str, run: _Run) -> None:
		# The rule lets `@The User` do this with no password, so none is asked for.
		result = run(["systemctl", "--no-ask-password", verb, name])
		if result.returncode != 0:
			raise operating_system_py_module.OperatingSystemError(
				f"systemd did not {verb} {name}: {py_lib_py_module.last_line(result)}"
			)

	@classmethod
	def start(cls, name: str, *, run: _Run) -> None:
		cls._tell("start", name=name, run=run)

	@classmethod
	def stop(cls, name: str, *, run: _Run) -> None:
		cls._tell("stop", name=name, run=run)

	@classmethod
	def restart(cls, name: str, *, run: _Run) -> None:
		cls._tell("restart", name=name, run=run)

	@staticmethod
	def runs(name: str, *, run: _Run) -> bool:
		return run(["systemctl", "is-active", name]).stdout.strip() == "active"

	@staticmethod
	def _shown(unit: str, *, run: _Run) -> dict[str, str] | None:
		# A `@Command` found on PATH can be one that does not run here, so only an exit
		# of 0 is an answer.
		result = run(["systemctl", "show", unit, "--property=LoadState,ActiveState,UnitFileState"])
		if result.returncode != 0:
			return None
		return dict(line.split("=", 1) for line in result.stdout.strip().splitlines() if "=" in line)

	@classmethod
	def state(cls, service: str, *, run: _Run) -> dict[str, bool]:
		shown = cls._shown(f"{service}.service", run=run)
		if shown is None:
			raise operating_system_py_module.OperatingSystemError("systemd does not answer")
		return {
			"installed": shown.get("LoadState") == "loaded",
			"running": shown.get("ActiveState") == "active",
			"starts_with_machine": shown.get("UnitFileState") == "enabled",
		}

	@classmethod
	def lacking(cls, install_file: dict, *, run: _Run) -> str | None:
		if _TURNED_ON not in install_file["text"]:
			return None
		unit = Path(install_file["path"]).name
		state = (cls._shown(unit, run=run) or {}).get("UnitFileState")
		if state == "enabled":
			return None
		return f"{unit} is {state or 'unknown to systemd'}, so it does not start at boot"

	@staticmethod
	def _template(kind: ServiceKind, *, user: str) -> str:
		# The instance is the path of the `@Grove` from the `@Orchard`, and `%I` undoes
		# its escaping. What differs from one `@Grove` to the next is read from the
		# `@Grove`, one word on each line, so a word with a space stays whole.
		grove = f"{_unit_path(kind.orchard)}/%I"
		command = " ".join(f'"{grove}/{part}"' for part in kind.command)
		return (
			f"# The `@{kind.title}` of the `@Grove` at %I, which sees that `@Grove` alone.\n"
			"[Unit]\n"
			f"Description=@{kind.title} of %I\n"
			# A service that fails at once is started again all the same.
			"StartLimitIntervalSec=0\n"
			"\n"
			"[Service]\n"
			f"User={_user_name(user)}\n"
			f"WorkingDirectory={grove}\n"
			f'ExecStart=/usr/bin/xargs --arg-file "{grove}/{_words_file(kind)}" --delimiter \\n --no-run-if-empty {command}\n'
			"Restart=always\n"
			"RestartSec=2\n"
			"NoNewPrivileges=yes\n"
			"ProtectHome=tmpfs\n"
			f'BindPaths="{grove}"\n'
		)

	@staticmethod
	def _rule(kind: ServiceKind, *, user: str) -> str:
		return (
			f"// Lets the account of `@The User` start, stop and restart each `@{kind.title}`, and no other unit.\n"
			"polkit.addRule(function (action, subject) {\n"
			f'\tif (action.id !== "org.freedesktop.systemd1.manage-units" || subject.user !== "{_user_name(user)}") {{\n'
			"\t\treturn polkit.Result.NOT_HANDLED;\n"
			"\t}\n"
			'\tvar unit = action.lookup("unit") || "";\n'
			'\tvar verb = action.lookup("verb") || "";\n'
			f'\tif (/^{kind.name}@.+\\.service$/.test(unit) && ["start", "stop", "restart"].indexOf(verb) !== -1) {{\n'
			"\t\treturn polkit.Result.YES;\n"
			"\t}\n"
			"\treturn polkit.Result.NOT_HANDLED;\n"
			"});\n"
		)

	@staticmethod
	def _boot_service(kind: ServiceKind, *, user: str) -> str:
		# It runs as `@The User`, so it starts nothing their account could not.
		_unit_path(kind.orchard)
		return (
			f"# Starts, at boot, each `@{kind.title}` the last sync left running.\n"
			"[Unit]\n"
			f"Description=Each @{kind.title} the last sync left running\n"
			"\n"
			"[Service]\n"
			"Type=oneshot\n"
			f"User={_user_name(user)}\n"
			f'ExecStart=/usr/bin/xargs --arg-file "{_list_path(kind)}" --delimiter \\n --no-run-if-empty -I {{}} '
			f"systemctl --no-ask-password --no-block start {kind.name}@{{}}.service\n"
			"\n"
			"[Install]\n"
			"WantedBy=multi-user.target\n"
		)

	@classmethod
	def install_files(cls, kind: ServiceKind, *, user: str) -> list[tuple[str, str, str]]:
		return [
			("service template", f"{_UNIT_FOLDER}/{kind.name}@.service", cls._template(kind, user=user)),
			("service rule", f"{_RULE_FOLDER}/50-{kind.name}.rules", cls._rule(kind, user=user)),
			("boot service", f"{_UNIT_FOLDER}/{kind.name}s.service", cls._boot_service(kind, user=user)),
		]

	@staticmethod
	def view_file(service: str, *, title: str, orchard: Path, owner: str) -> tuple[str, str, str]:
		return (
			f"{service} view",
			f"{_UNIT_FOLDER}/{service}.service.d/{owner}.conf",
			f"# {title} sees the `@Orchard` alone, and only reads it.\n"
			"[Service]\n"
			"ProtectHome=tmpfs\n"
			f'BindReadOnlyPaths="{_unit_path(orchard)}"\n',
		)


# ---------------------------------------------------------------------------
# Public
# ---------------------------------------------------------------------------

_WAYS = {
	"Unix OS": None,
	"Ubuntu OS": _Systemd,
	"WSL OS": _Systemd,
	"Mac OS": None,
	"Windows OS": None,
}


def _way() -> type[_Systemd]:
	# A service is never run without the bounds it was given, so an
	# `@Operating System` with no way to keep them runs none.
	return operating_system_py_module.way_here(_WAYS, job="keep a service within its bounds")


def _at(install_file: tuple[str, str, str], *, system_folder: Path | None) -> dict:
	name, path, text = install_file
	return {"name": name, "path": str(Path(system_folder or "/") / path), "text": text}


def install_files(kind: ServiceKind, *, user: str, system_folder: Path | None = None) -> list[dict]:
	return [_at(install_file, system_folder=system_folder) for install_file in _way().install_files(kind, user=user)]


def view_file(service: str, *, title: str, orchard: Path, owner: str, system_folder: Path | None = None) -> dict:
	return _at(_way().view_file(service, title=title, orchard=orchard, owner=owner), system_folder=system_folder)


def install_file_lacks(install_file: dict, *, run: Callable[..., subprocess.CompletedProcess[str]] | None = None) -> str | None:
	path = Path(install_file["path"])
	try:
		held = path.read_bytes()
	except FileNotFoundError:
		return f"{path} is missing"
	except OSError as exc:
		return f"{path} cannot be read by this account ({type(exc).__name__})"
	if held != install_file["text"].encode("utf-8"):
		return f"{path} differs from the text the install writes"
	return _way().lacking(install_file, run=run or py_lib_py_module.run_command_line)


def service_state(service: str, *, run: Callable[..., subprocess.CompletedProcess[str]] | None = None) -> dict[str, bool]:
	return _way().state(service, run=run or py_lib_py_module.run_command_line)


def service_name(kind: ServiceKind, *, grove: Path) -> str:
	way = _way()
	return way.name(kind, key=way.key(kind, grove=grove))


def service_runs(kind: ServiceKind, *, grove: Path, run: Callable[..., subprocess.CompletedProcess[str]] | None = None) -> bool:
	return _way().runs(service_name(kind, grove=grove), run=run or py_lib_py_module.run_command_line)


def service_is_kept(kind: ServiceKind, *, grove: Path) -> bool:
	return _way().key(kind, grove=grove) in _listed(kind)


def restart_service(kind: ServiceKind, *, grove: Path, run: Callable[..., subprocess.CompletedProcess[str]] | None = None) -> None:
	_way().restart(service_name(kind, grove=grove), run=run or py_lib_py_module.run_command_line)


def sync_services(kind: ServiceKind, *, words: dict[Path, Sequence[str]], run: Callable[..., subprocess.CompletedProcess[str]] | None = None) -> dict:
	run = run or py_lib_py_module.run_command_line
	way = _way()
	keys = {grove: way.key(kind, grove=grove) for grove in words}
	names = {grove: way.name(kind, key=key) for grove, key in keys.items()}
	before = {way.name(kind, key=key) for key in _listed(kind)}

	failed: dict[str, str] = {}

	def _done(act: Callable[..., None], *, among: Sequence[str]) -> list[str]:
		# One service that fails holds no other back.
		done = []
		for name in among:
			try:
				act(name, run=run)
				done.append(name)
			except operating_system_py_module.OperatingSystemError as exc:
				failed[name] = str(exc)
		return done

	removed = _done(way.stop, among=sorted(before - set(names.values())))

	written: list[str] = []
	new: list[str] = []
	changed: list[str] = []
	for grove, name in sorted(names.items(), key=lambda item: item[1]):
		if _land(grove / _words_file(kind), text="".join(f"{word}\n" for word in words[grove])):
			written.append(name)
			if name in before:
				changed.append(name)
		if name not in before:
			new.append(name)
	# What starts each service with the `@Machine` reads the list, so the list is
	# in place before anything starts.
	_land(_list_path(kind), text="".join(f"{key}\n" for key in sorted(keys.values())))

	# A service whose words did not change is left as it runs, or as `@The User`
	# stopped it.
	started, restarted = _done(way.start, among=new), _done(way.restart, among=changed)
	return {"written": written, "removed": removed, "started": started, "restarted": restarted, "failed": failed}

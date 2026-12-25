import os
import plistlib
import re
import shutil
import string
import subprocess
import time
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

def _command(kind: ServiceKind, *, grove: str) -> list[str]:
	# Options belong to the program. Only the paths start in the chosen `@Grove`.
	return [
		word if index and word.startswith("-") else f"{grove}/{word}"
		for index, word in enumerate(kind.command)
	]


def _reader_command(orchard: Path, *, command: Sequence[str]) -> list[str]:
	return [str(orchard_py_module.heirloom_folder(orchard) / command[0]), *command[1:]]


def _words_file(kind: ServiceKind) -> str:
	# In a `@Grove`, each word its service is started with, one on each line.
	return f".cache/{kind.name}"


def _list_path(kind: ServiceKind) -> Path:
	# In the `@Heirloom`, the key of each service the last sync was asked for. What starts
	# each service with the `@Machine` reads it, so one that failed to start stays on it.
	return orchard_py_module.heirloom_folder(kind.orchard) / f".cache/{kind.name}s"


def _failed_path(kind: ServiceKind) -> Path:
	# In the `@Heirloom`, the key of each service whose last start, restart or stop failed.
	return orchard_py_module.heirloom_folder(kind.orchard) / f".cache/{kind.name}s-failed"


def _keys(path: Path) -> list[str]:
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


def _land_failed(kind: ServiceKind, *, keys: set[str]) -> None:
	path = _failed_path(kind)
	if keys:
		_land(path, text="".join(f"{key}\n" for key in sorted(keys)))
	else:
		path.unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# systemd
# ---------------------------------------------------------------------------

# systemd reads each of these as its own in a path, between double quotes as well.
_UNIT_OWN = frozenset('%$"\\:\n\r')
# systemd keeps each of these as it is in the name of an instance, and escapes
# every other byte.
_INSTANCE_KEPT = frozenset(string.ascii_letters + string.digits + ":_.")
# One byte of a name, as `_escaped` writes each byte systemd does not keep.
_ESCAPED_BYTE = re.compile(r"\\x([0-9a-f]{2})")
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


def _unescaped(key: str) -> str:
	# What `%I` gives a template: the path a key was made from.
	pieces = _ESCAPED_BYTE.split(key)
	return b"".join(
		bytes([int(piece, 16)]) if index % 2 else piece.replace("-", "/").encode("ascii")
		for index, piece in enumerate(pieces)
	).decode("utf-8")


class _Systemd:
	reader_socket_mode = 0o660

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
	def start(cls, kind: ServiceKind, *, key: str, run: _Run) -> None:
		cls._tell("start", name=cls.name(kind, key=key), run=run)

	@classmethod
	def stop(cls, kind: ServiceKind, *, key: str, run: _Run) -> None:
		cls._tell("stop", name=cls.name(kind, key=key), run=run)

	@classmethod
	def restart(cls, kind: ServiceKind, *, key: str, run: _Run) -> None:
		cls._tell("restart", name=cls.name(kind, key=key), run=run)

	@classmethod
	def runs(cls, kind: ServiceKind, *, key: str, run: _Run) -> bool:
		return run(["systemctl", "is-active", cls.name(kind, key=key)]).stdout.strip() == "active"

	@staticmethod
	def _shown(unit: str, *, run: _Run) -> dict[str, str]:
		result = run(["systemctl", "show", unit, "--property=LoadState,ActiveState,UnitFileState"])
		if result.returncode != 0:
			raise operating_system_py_module.OperatingSystemError(
				f"could not read {unit} from systemd ({py_lib_py_module.last_line(result)})"
			)
		shown = dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)
		load = shown.get("LoadState")
		if load not in ("loaded", "not-found"):
			raise operating_system_py_module.OperatingSystemError(
				f"systemd reports {load or 'no load state'} for {unit}"
			)
		return shown

	@classmethod
	def state(cls, service: str, *, run: _Run) -> dict[str, bool]:
		shown = cls._shown(f"{service}.service", run=run)
		if shown["LoadState"] == "loaded" and not (shown.get("ActiveState") and shown.get("UnitFileState")):
			raise operating_system_py_module.OperatingSystemError(f"systemd gave an incomplete state for {service}.service")
		return {
			"installed": shown["LoadState"] == "loaded",
			"running": shown.get("ActiveState") == "active",
			"starts_with_machine": shown.get("UnitFileState") == "enabled",
		}

	@classmethod
	def lacking(cls, install_file: dict, *, run: _Run) -> str | None:
		if _TURNED_ON not in install_file["text"]:
			return None
		unit = Path(install_file["path"]).name
		try:
			shown = cls._shown(unit, run=run)
		except operating_system_py_module.OperatingSystemError as exc:
			return str(exc)
		state = shown.get("UnitFileState")
		if state == "enabled" and "Type=oneshot" not in install_file["text"] and shown.get("ActiveState") != "active":
			return f"{unit} is not running"
		if state == "enabled":
			return None
		if not state:
			return f"systemd did not say whether {unit} starts at boot"
		return f"{unit} is {state}, so it does not start at boot"

	@staticmethod
	def _template(kind: ServiceKind, *, user: str) -> str:
		# The instance is the path of the `@Grove` from the `@Orchard`, and `%I` undoes
		# its escaping. What differs from one `@Grove` to the next is read from the
		# `@Grove`, one word on each line, so a word with a space stays whole.
		grove = f"{_unit_path(kind.orchard)}/%I"
		command = " ".join(f'"{part}"' for part in _command(kind, grove=grove))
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
	def reader_file(service: str, *, orchard: Path, user: str, group: str, command: Sequence[str]) -> tuple[str, str, str]:
		# The executable and all of its arguments are fixed at install. No other
		# `@Grove` can supply a command with this view.
		heirloom = orchard_py_module.heirloom_folder(orchard)
		execute = " ".join(f'"{part}"' for part in _reader_command(orchard, command=command))
		return (
			f"{service} reader",
			f"{_UNIT_FOLDER}/{service}.service",
			"[Unit]\n"
			f"Description={service} in the serving Heirloom\n"
			"StartLimitIntervalSec=0\n"
			"\n"
			"[Service]\n"
			f"User={_user_name(user)}\n"
			f"Group={_user_name(group)}\n"
			f"WorkingDirectory={heirloom}\n"
			f"ExecStart={execute}\n"
			"Restart=always\n"
			"RestartSec=2\n"
			"NoNewPrivileges=yes\n"
			"ProtectHome=tmpfs\n"
			f'BindReadOnlyPaths="{_unit_path(orchard)}"\n'
			f'BindPaths="{heirloom}/.cache"\n'
			"\n"
			"[Install]\n"
			"WantedBy=multi-user.target\n",
		)

	@staticmethod
	def view_file(service: str, *, title: str, orchard: Path, owner: str, command: Sequence[str]) -> tuple[str, str, str]:
		# The package of the service gives the unit that runs `command`, so the view is all that is added.
		return (
			f"{service} view",
			f"{_UNIT_FOLDER}/{service}.service.d/{owner}.conf",
			f"# {title} sees the `@Orchard` alone, and only reads it.\n"
			"[Service]\n"
			"ProtectHome=tmpfs\n"
			f'BindReadOnlyPaths="{_unit_path(orchard)}"\n',
		)

	@staticmethod
	def config_folder(service: str) -> Path:
		return Path("/etc") / service

	@staticmethod
	def holds_loopback_port(service: str, *, port: int) -> bool:
		# The package of a service that answers the web gives it each port below 1024.
		return True


# ---------------------------------------------------------------------------
# launchd
# ---------------------------------------------------------------------------

# In the home folder of `@The User`: where launchd reads each LaunchAgent as they log in, and
# where a LaunchAgent keeps what its program prints.
_LAUNCH_AGENT_FOLDER = "Library/LaunchAgents"
_LOG_FOLDER = "Library/Logs"
# The home folder of each account sits here, so a view closes it, and opens what the
# service may see.
_HOMES = Path("/Users")
# What a program writes outside its view: the devices, and what it keeps for a moment.
_SCRATCH = ("/dev", "/private/tmp", "/private/var/tmp", "/private/var/folders")
# Run by `sh`: takes each line of the file named first as one word, and becomes the
# program named after it, started on those words.
_ON_ITS_WORDS = 'IFS="\n"; set -f; exec "$@" $(cat "$0")'
_SECONDS_BETWEEN_STARTS = 2
# launchd says a LaunchAgent is let go a moment before it is, and loads none it still
# holds, so it is asked this many times, this far apart.
_LET_GO_ASKS = 20
_LET_GO_SECONDS = 0.25
_RUNNING = re.compile(r"^\tstate = running$", re.MULTILINE)


def _homebrew() -> Path:
	# The folder Homebrew installs under, which is `/opt/homebrew` on Apple silicon.
	return Path(shutil.which("brew") or "/opt/homebrew/bin/brew").parent.parent


def _quoted(path: Path) -> str:
	# Between double quotes, a profile reads a backslash and a double quote as its own.
	return '"' + str(path).replace("\\", "\\\\").replace('"', '\\"') + '"'


def _profile(*, reads: Sequence[Path], writes: Sequence[Path]) -> str:
	# A later rule overrules an earlier one. Nothing is written but what the view opens
	# and `_SCRATCH`, and nothing of a home folder is read but what the view opens.
	lines = ["(version 1)", "(allow default)", "(deny file-write*)", f"(deny file-read* (subpath {_quoted(_HOMES)}))"]
	lines += [f"(allow file-read* (subpath {_quoted(path)}))" for path in reads]
	lines += [f"(allow file-read* file-write* (subpath {_quoted(path)}))" for path in writes]
	# A program finds its own folder by asking after each folder above it, and learns
	# no more of one than that it is there.
	above = sorted({parent for path in (*reads, *writes) for parent in path.parents if parent.is_relative_to(_HOMES)})
	lines += [f"(allow file-read-metadata (literal {_quoted(parent)}))" for parent in above]
	lines += [f'(allow file-write* (subpath "{path}"))' for path in _SCRATCH]
	return "\n".join(lines) + "\n"


class _Launchd:
	reader_socket_mode = 0o600

	@staticmethod
	def key(kind: ServiceKind, *, grove: Path) -> str:
		return _escaped(grove.relative_to(kind.orchard).as_posix())

	@staticmethod
	def name(kind: ServiceKind, *, key: str) -> str:
		return f"{kind.name}@{key}"

	@staticmethod
	def _installed(service: str) -> str:
		# Homebrew names a LaunchAgent of its own for the service, which runs with no view.
		return f"orchard-{service}"

	@staticmethod
	def _domain() -> str:
		return f"gui/{os.getuid()}"

	@staticmethod
	def _launch_agent_path(label: str) -> Path:
		return Path.home() / _LAUNCH_AGENT_FOLDER / f"{label}.plist"

	@staticmethod
	def _launch_agent_text(
		label: str, *, profile: str, program: Sequence[str], folder: Path | None = None, variables: dict[str, str] | None = None
	) -> str:
		log = str(Path.home() / _LOG_FOLDER / f"{label}.log")
		launch_agent: dict = {
			"Label": label,
			"ProgramArguments": ["/usr/bin/sandbox-exec", "-p", profile, *program],
			"RunAtLoad": True,
			"KeepAlive": True,
			"ThrottleInterval": _SECONDS_BETWEEN_STARTS,
			"StandardOutPath": log,
			"StandardErrorPath": log,
		}
		if folder is not None:
			launch_agent["WorkingDirectory"] = str(folder)
		if variables is not None:
			launch_agent["EnvironmentVariables"] = variables
		return plistlib.dumps(launch_agent).decode("utf-8")

	@classmethod
	def _launch_agent(cls, kind: ServiceKind, *, key: str) -> str:
		grove = kind.orchard / _unescaped(key)
		return cls._launch_agent_text(
			cls.name(kind, key=key),
			profile=_profile(reads=[], writes=[grove]),
			# The words are read as the program starts, so a restart takes up a change in them.
			program=["/bin/sh", "-c", _ON_ITS_WORDS, str(grove / _words_file(kind)), *_command(kind, grove=str(grove))],
			folder=grove,
		)

	@classmethod
	def _shown(cls, label: str, *, run: _Run) -> str | None:
		result = run(["launchctl", "print", f"{cls._domain()}/{label}"])
		return result.stdout if result.returncode == 0 else None

	@staticmethod
	def _tell(arguments: Sequence[str], *, act: str, label: str, run: _Run) -> None:
		result = run(["launchctl", *arguments])
		if result.returncode != 0:
			raise operating_system_py_module.OperatingSystemError(
				f"launchd did not {act} {label}: {py_lib_py_module.last_line(result)}"
			)

	@classmethod
	def _load(cls, label: str, *, act: str, run: _Run) -> None:
		# launchd reads the file of a LaunchAgent once, as it loads it, so one it holds is let go first.
		if cls._shown(label, run=run) is not None:
			cls._tell(["bootout", f"{cls._domain()}/{label}"], act=act, label=label, run=run)
			for _ in range(_LET_GO_ASKS):
				if cls._shown(label, run=run) is None:
					break
				time.sleep(_LET_GO_SECONDS)
		cls._tell(["bootstrap", cls._domain(), str(cls._launch_agent_path(label))], act=act, label=label, run=run)

	@classmethod
	def start(cls, kind: ServiceKind, *, key: str, run: _Run) -> None:
		label = cls.name(kind, key=key)
		_land(cls._launch_agent_path(label), text=cls._launch_agent(kind, key=key))
		cls._load(label, act="start", run=run)

	@classmethod
	def stop(cls, kind: ServiceKind, *, key: str, run: _Run) -> None:
		label = cls.name(kind, key=key)
		if cls._shown(label, run=run) is not None:
			cls._tell(["bootout", f"{cls._domain()}/{label}"], act="stop", label=label, run=run)
		# With its file gone, launchd loads the LaunchAgent at no later login.
		cls._launch_agent_path(label).unlink(missing_ok=True)

	@classmethod
	def restart(cls, kind: ServiceKind, *, key: str, run: _Run) -> None:
		label = cls.name(kind, key=key)
		if _land(cls._launch_agent_path(label), text=cls._launch_agent(kind, key=key)) or cls._shown(label, run=run) is None:
			cls._load(label, act="restart", run=run)
		else:
			cls._tell(["kickstart", "-k", f"{cls._domain()}/{label}"], act="restart", label=label, run=run)

	@classmethod
	def runs(cls, kind: ServiceKind, *, key: str, run: _Run) -> bool:
		shown = cls._shown(cls.name(kind, key=key), run=run)
		return shown is not None and _RUNNING.search(shown) is not None

	@classmethod
	def state(cls, service: str, *, run: _Run) -> dict[str, bool]:
		# launchd keeps the LaunchAgents of an account from its login at the screen of the `@Machine` on.
		if run(["launchctl", "print", cls._domain()]).returncode != 0:
			raise operating_system_py_module.OperatingSystemError(
				"launchd keeps no LaunchAgent for this account, which is not logged in at the screen of the `@Machine`"
			)
		label = cls._installed(service)
		shown = cls._shown(label, run=run)
		return {
			# Homebrew gives the program and starts no service, so the LaunchAgent is one of the install files.
			"installed": (_homebrew() / "bin" / service).is_file(),
			"running": shown is not None and _RUNNING.search(shown) is not None,
			# A LaunchAgent starts at each login from the day it is loaded.
			"starts_with_machine": shown is not None,
		}

	@classmethod
	def lacking(cls, install_file: dict, *, run: _Run) -> str | None:
		label = Path(install_file["path"]).stem
		shown = cls._shown(label, run=run)
		if shown is None:
			return f"{label} is not loaded, so launchd does not keep it running"
		if _RUNNING.search(shown) is None:
			return f"{label} is not running"
		return None

	@staticmethod
	def install_files(kind: ServiceKind, *, user: str) -> list[tuple[str, str, str]]:
		# `@The User` owns each LaunchAgent, which a sync writes, so nothing waits on root.
		return []

	@classmethod
	def reader_file(cls, service: str, *, orchard: Path, user: str, group: str, command: Sequence[str]) -> tuple[str, str, str]:
		label = cls._installed(service)
		heirloom = orchard_py_module.heirloom_folder(orchard)
		return (
			f"{service} reader",
			str(cls._launch_agent_path(label).relative_to("/")),
			cls._launch_agent_text(
				label,
				profile=_profile(reads=[orchard], writes=[heirloom / ".cache"]),
				program=_reader_command(orchard, command=command),
				folder=heirloom,
			),
		)

	@classmethod
	def view_file(cls, service: str, *, title: str, orchard: Path, owner: str, command: Sequence[str]) -> tuple[str, str, str]:
		# Homebrew starts no service, so the LaunchAgent that runs `command` is written whole, view and all.
		label = cls._installed(service)
		homebrew = _homebrew()
		# What the service keeps for itself sits under Homebrew, since its view closes the home folder.
		state = homebrew / "var" / service
		return (
			f"{service} view",
			str(cls._launch_agent_path(label).relative_to("/")),
			cls._launch_agent_text(
				label,
				profile=_profile(reads=[orchard], writes=[state]),
				program=[str(homebrew / "bin" / command[0]), *command[1:]],
				variables={"HOME": str(state), "XDG_CONFIG_HOME": str(state), "XDG_DATA_HOME": str(state)},
			),
		)

	@staticmethod
	def config_folder(service: str) -> Path:
		return _homebrew() / "etc" / service

	@staticmethod
	def holds_loopback_port(service: str, *, port: int) -> bool:
		# macOS keeps each port below 1024 on the loopback address for root.
		return port >= 1024


# ---------------------------------------------------------------------------
# Public
# ---------------------------------------------------------------------------

_WAYS = {
	"Unix OS": None,
	"Ubuntu OS": _Systemd,
	"WSL OS": _Systemd,
	"Mac OS": _Launchd,
	"Windows OS": None,
}


def _way() -> type[_Systemd] | type[_Launchd]:
	# A service is never run without the bounds it was given, so an
	# `@Operating System` with no way to keep them runs none.
	return operating_system_py_module.way_here(_WAYS, job="keep a service within its bounds")


def _at(install_file: tuple[str, str, str], *, system_folder: Path | None) -> dict:
	name, path, text = install_file
	return {"name": name, "path": str(Path(system_folder or "/") / path), "text": text}


def install_files(kind: ServiceKind, *, user: str, system_folder: Path | None = None) -> list[dict]:
	return [_at(install_file, system_folder=system_folder) for install_file in _way().install_files(kind, user=user)]


def reader_socket_mode() -> int:
	return _way().reader_socket_mode


def reader_file(
	service: str, *, orchard: Path, user: str, group: str, command: Sequence[str], system_folder: Path | None = None
) -> dict:
	return _at(
		_way().reader_file(service, orchard=orchard, user=user, group=group, command=command), system_folder=system_folder
	)


def view_file(
	service: str, *, title: str, orchard: Path, owner: str, command: Sequence[str], system_folder: Path | None = None
) -> dict:
	return _at(
		_way().view_file(service, title=title, orchard=orchard, owner=owner, command=command), system_folder=system_folder
	)


def service_config_folder(service: str) -> Path:
	return _way().config_folder(service)


def service_holds_loopback_port(service: str, *, port: int) -> bool:
	return _way().holds_loopback_port(service, port=port)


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
	way = _way()
	return way.runs(kind, key=way.key(kind, grove=grove), run=run or py_lib_py_module.run_command_line)


def service_is_kept(kind: ServiceKind, *, grove: Path) -> bool:
	return _way().key(kind, grove=grove) in _keys(_list_path(kind))


def restart_service(kind: ServiceKind, *, grove: Path, run: Callable[..., subprocess.CompletedProcess[str]] | None = None) -> None:
	way = _way()
	key = way.key(kind, grove=grove)
	way.restart(kind, key=key, run=run or py_lib_py_module.run_command_line)
	# The service runs on its words now, so the next sync has nothing to try again.
	_land_failed(kind, keys=set(_keys(_failed_path(kind))) - {key})


def sync_services(kind: ServiceKind, *, words: dict[Path, Sequence[str]], run: Callable[..., subprocess.CompletedProcess[str]] | None = None) -> dict:
	run = run or py_lib_py_module.run_command_line
	way = _way()
	keys = {grove: way.key(kind, grove=grove) for grove in words}
	before = set(_keys(_list_path(kind)))
	unsettled = set(_keys(_failed_path(kind)))

	def _name(key: str) -> str:
		return way.name(kind, key=key)

	failed: dict[str, str] = {}
	failed_keys: set[str] = set()

	def _done(act: Callable[..., None], *, among: Sequence[str]) -> list[str]:
		# One service that fails holds no other back.
		done = []
		for key in among:
			try:
				act(kind, key=key, run=run)
				done.append(_name(key))
			except operating_system_py_module.OperatingSystemError as exc:
				failed[_name(key)] = str(exc)
				failed_keys.add(key)
		return done

	removed = _done(way.stop, among=sorted((before | unsettled) - set(keys.values()), key=_name))

	written: list[str] = []
	new: list[str] = []
	changed: list[str] = []
	for grove, key in sorted(keys.items(), key=lambda item: _name(item[1])):
		rewritten = _land(grove / _words_file(kind), text="".join(f"{word}\n" for word in words[grove]))
		if rewritten:
			written.append(_name(key))
		# A restart starts a service that does not run, and puts one that does on its
		# words, so it makes good whichever of the three failed.
		if key in unsettled or (rewritten and key in before):
			changed.append(key)
		elif key not in before:
			new.append(key)
	# What starts each service with the `@Machine` reads the list, so the list is
	# in place before anything starts.
	_land(_list_path(kind), text="".join(f"{key}\n" for key in sorted(keys.values())))

	# A service whose words did not change is left as it runs, or as `@The User`
	# stopped it.
	started, restarted = _done(way.start, among=new), _done(way.restart, among=changed)
	_land_failed(kind, keys=failed_keys)
	return {"written": written, "removed": removed, "started": started, "restarted": restarted, "failed": failed}

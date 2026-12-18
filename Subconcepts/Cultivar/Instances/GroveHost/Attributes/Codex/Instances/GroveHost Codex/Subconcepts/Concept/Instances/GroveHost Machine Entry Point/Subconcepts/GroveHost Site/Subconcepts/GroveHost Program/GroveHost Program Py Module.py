import re
from collections.abc import Sequence
from pathlib import Path

import py_bootstrap

import mdai_file_py_module
import operating_system_service_py_module
import py_lib_py_module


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
	concept = Path(__file__).resolve().parent.relative_to(py_bootstrap.GROVE_FOLDER_ROOT)
	return grove / concept / py_lib_py_module.ARTIFACTS_COLLECTOR / _ARTIFACT / f"{_ARTIFACT}.mdai"


def _hold_to_declaration(*, service: str, arguments: Sequence[str]) -> None:
	if not _SERVICE_NAME.fullmatch(service):
		raise ValueError(f"its service `{service}` is no name `pycli` starts a service under")
	for argument in arguments:
		if _LINE_BREAKS.intersection(argument):
			raise ValueError(f"its argument {argument!r} holds a line break, which would split it in two")


def declared_grovehost_program(grove: Path) -> dict | None:
	path = _declaration_path(grove)
	if not path.is_file():
		return None
	try:
		document = mdai_file_py_module.MdaiFile.from_path(path)
		mdai_body_sections = {
			name: document.get_mdai_heading(name, required=False)
			for name in (_SERVICE_MDAI_BODY_SECTION, _ARGUMENTS_MDAI_BODY_SECTION, _PORT_MDAI_BODY_SECTION)
		}
	except (OSError, ValueError, mdai_file_py_module.MdaiError) as exc:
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
	path.parent.mkdir(parents=True, exist_ok=True)
	path.write_text(_declaration_text(service=service, arguments=arguments, port=port), encoding="utf-8")
	return path


# ---------------------------------------------------------------------------
# Unit
# ---------------------------------------------------------------------------

def service_kind(orchard: Path) -> operating_system_service_py_module.ServiceKind:
	return operating_system_service_py_module.ServiceKind(
		name="grovehost-program",
		title="GroveHost Program",
		orchard=orchard,
		command=(".venv/bin/python", "py_entry.py"),
	)


def service_words(grovehost_program: dict) -> list[str]:
	return [grovehost_program["service"], *grovehost_program["arguments"], "--port", str(grovehost_program["port"])]

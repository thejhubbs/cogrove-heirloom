from pathlib import Path

import py_bootstrap

import grovehost_program_py_module
import mdai_file_py_module
import operating_system_service_py_module
import orchard_py_module
import py_lib_py_module


_ARTIFACT = "GroveHost Machine Entry Point Artifact"
_TEMPLATE = "GroveHost Machine Entry Point File Template"
_ADDRESS_MDAI_BODY_SECTION = "Address"
_LOCALHOST = "localhost"

# The service the package of Caddy installs.
CADDY_SERVICE = "caddy"
_CONFIG_FOLDER = Path("/etc/caddy")
_MAIN_CONFIG = "Caddyfile"
_GROVEHOST_MACHINE_ENTRY_POINT_SITE_CONFIG_FOLDER = "sites"

# Where the `@GroveHost Machine Entry Point - Address` is `localhost`, Caddy makes no certificate and answers
# the `@Machine` it runs on alone.
_LOCAL_OPTIONS = "{\n\tauto_https off\n\tdefault_bind 127.0.0.1\n}\n\n"
# Each `@GroveHost Machine Entry Point - Site Config`, then the site block a name no `@Grove` claims falls to.
_GROVEHOST_MACHINE_ENTRY_POINT_SITE_CONFIGS_THEN_NO_GROVE = f"import {_GROVEHOST_MACHINE_ENTRY_POINT_SITE_CONFIG_FOLDER}/*.caddy\n\nhttp:// {{\n\trespond 404\n}}\n"


# ---------------------------------------------------------------------------
# Place
# ---------------------------------------------------------------------------

def heirloom_orchard(*, py_cli_command: str, root: Path | None = None) -> Path:
	grove = py_lib_py_module.primary_grove_folder(root=root)
	place, orchard = orchard_py_module.orchard_place(root=root)
	if place == orchard_py_module.NO_ORCHARD:
		raise ValueError(
			f"{grove} sits in no `@Orchard`, and `@GroveHost` is one entry point for an `@Orchard`, "
			f"so there is none here. {py_cli_command} runs in the `@Heirloom` of an `@Orchard`."
		)
	if place == orchard_py_module.INSIDE_GROVES:
		heirloom = orchard_py_module.heirloom_folder(orchard)
		raise ValueError(
			f"{grove} is another `@Grove` in this `@Orchard`, and `@GroveHost` acts in the `@Heirloom` alone: {heirloom}. "
			f'Run it there: pycli -C "{heirloom}" {py_cli_command}'
		)
	# What a `@Work Grove` holds is served once it reaches the `@Grove` it sits in.
	if py_lib_py_module.is_work_grove(root=root):
		raise ValueError(
			f"{Path(root or py_bootstrap.GROVE_FOLDER_ROOT)} is a `@Work Grove`, and `@GroveHost` serves "
			f'the `@Grove` alone: {grove}. Run it there: pycli -C "{grove}" {py_cli_command}'
		)
	return orchard


# ---------------------------------------------------------------------------
# The `@Artifact`
# ---------------------------------------------------------------------------

def _record_path(root: Path | None) -> Path:
	# The `@Artifact` sits in the `Artifacts/` collector of its `@Concept`, beside this
	# file, wherever the `@Concept` is moved.
	concept = Path(__file__).resolve().parent
	if root is not None:
		concept = Path(root) / concept.relative_to(py_bootstrap.GROVE_FOLDER_ROOT)
	return concept / py_lib_py_module.ARTIFACTS_COLLECTOR / _ARTIFACT / f"{_ARTIFACT}.mdai"


def _is_address(text: str) -> bool:
	if text == _LOCALHOST:
		return True
	labels = text.split(".")
	return len(labels) > 1 and all(py_lib_py_module.is_hostname_label(label) for label in labels)


def orchard_address(*, root: Path | None = None) -> str:
	path = _record_path(root)
	# A stub is the `@Mdai File Title` alone, and reads as an `@Artifact` not yet filled.
	mdai_body_section = None
	if path.is_file():
		mdai_body_section = mdai_file_py_module.MdaiFile.from_path(path).get_mdai_heading(_ADDRESS_MDAI_BODY_SECTION, required=False)
	address = mdai_body_section.mdai_heading_body_text if mdai_body_section is not None else ""
	if not address:
		raise ValueError(
			f"`@{_ARTIFACT}` is unfilled, so this `@Orchard` has no address: {path}. "
			f"Fill it from `@{_TEMPLATE}`, with `{_LOCALHOST}`, which keeps the `@Orchard` to the `@Machine` it is on, "
			"or the domain it is served under."
		)
	if not _is_address(address):
		raise ValueError(
			f"`@{_ARTIFACT}` gives {address!r} under {_ADDRESS_MDAI_BODY_SECTION}, which is neither "
			f"`{_LOCALHOST}` nor a domain such as `example.com`: {path}"
		)
	return address


# ---------------------------------------------------------------------------
# Main config
# ---------------------------------------------------------------------------

def main_config(address: str) -> str:
	return (_LOCAL_OPTIONS if address == _LOCALHOST else "") + _GROVEHOST_MACHINE_ENTRY_POINT_SITE_CONFIGS_THEN_NO_GROVE


def main_config_path(*, config_folder: Path | None = None) -> Path:
	return Path(config_folder or _CONFIG_FOLDER) / _MAIN_CONFIG


def site_config_folder(*, config_folder: Path | None = None) -> Path:
	return Path(config_folder or _CONFIG_FOLDER) / _GROVEHOST_MACHINE_ENTRY_POINT_SITE_CONFIG_FOLDER


# ---------------------------------------------------------------------------
# What the install writes beside Caddy's config
# ---------------------------------------------------------------------------

def machine_files(orchard: Path, *, user: str, system_folder: Path | None = None) -> list[dict]:
	# Caddy sees the `@Orchard` and only reads it. Each `@GroveHost Program` sees its own
	# `@Grove` alone.
	return [
		operating_system_service_py_module.view_file(
			CADDY_SERVICE, title="Caddy", orchard=orchard, owner="grovehost", system_folder=system_folder
		),
		*operating_system_service_py_module.install_files(
			grovehost_program_py_module.service_kind(orchard), user=user, system_folder=system_folder
		),
	]

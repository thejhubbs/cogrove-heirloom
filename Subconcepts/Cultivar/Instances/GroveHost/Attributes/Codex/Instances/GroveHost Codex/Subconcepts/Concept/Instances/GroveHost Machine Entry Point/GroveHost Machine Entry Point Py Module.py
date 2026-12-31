from pathlib import Path

import py_bootstrap

import grovehost_program_py_module
import artifact_history_py_module
import mdai_file_py_module
import operating_system_service_py_module
import orchard_py_module
import py_cli_py_module
import py_lib_py_module


_ARTIFACT = "GroveHost Machine Entry Point Artifact"
_TEMPLATE = "GroveHost Machine Entry Point File Template"
_ADDRESS_MDAI_BODY_SECTION = "Address"
_LOCALHOST = "localhost"

# The service of Caddy, by the name of its package.
CADDY_SERVICE = "caddy"
SITE_SOCKET = ".cache/grovehost-site.sock"
_MAIN_CONFIG = "Caddyfile"
_GROVEHOST_MACHINE_ENTRY_POINT_SITE_CONFIG_FOLDER = "sites"

# The port of the web, which an address leaves unsaid.
_WEB_PORT = 80
# The port Caddy answers on at `localhost`, where its service may not hold `_WEB_PORT` there.
_LOCAL_PORT_WITH_NO_ROOT = 2015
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
			f"{grove} sits in no `@Orchard` (`@Orchard - Place`), and `@GroveHost` is one entry point for an `@Orchard`, "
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
	concept = (root or py_bootstrap.GROVE_FOLDER_ROOT) / py_bootstrap.code_path(__file__).parent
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
	rel = path.relative_to(root or py_bootstrap.GROVE_FOLDER_ROOT).as_posix()
	text = artifact_history_py_module.snapshot(root=root).read_text(rel)
	if text is not None:
		mdai_body_section = mdai_file_py_module.MdaiFile.from_text(text).get_mdai_heading(_ADDRESS_MDAI_BODY_SECTION, required=False)
	address = mdai_body_section.mdai_heading_body_text if mdai_body_section is not None else ""
	if not address:
		raise ValueError(
			f"No committed `@{_ARTIFACT}` gives an address, so this `@Orchard` has none: {path}. "
			f"Fill and commit it from `@{_TEMPLATE}`, with `{_LOCALHOST}`, which keeps the `@Orchard` to the `@Machine` it is on, "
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

def _local_port() -> int:
	if operating_system_service_py_module.service_holds_loopback_port(CADDY_SERVICE, port=_WEB_PORT):
		return _WEB_PORT
	return _LOCAL_PORT_WITH_NO_ROOT


def site_address(hostname: str, *, address: str) -> str:
	if address != _LOCALHOST:
		return f"https://{hostname}"
	port = _local_port()
	return f"http://{hostname}" if port == _WEB_PORT else f"http://{hostname}:{port}"


def main_config(address: str) -> str:
	if address != _LOCALHOST:
		return _GROVEHOST_MACHINE_ENTRY_POINT_SITE_CONFIGS_THEN_NO_GROVE
	# Where the `@GroveHost Machine Entry Point - Address` is `localhost`, Caddy makes no certificate and
	# answers the `@Machine` it runs on alone.
	port = _local_port()
	options = ["auto_https off", "default_bind 127.0.0.1", *([] if port == _WEB_PORT else [f"http_port {port}"])]
	return "{\n" + "".join(f"\t{option}\n" for option in options) + "}\n\n" + _GROVEHOST_MACHINE_ENTRY_POINT_SITE_CONFIGS_THEN_NO_GROVE


def _config_folder(config_folder: Path | None) -> Path:
	return Path(config_folder or operating_system_service_py_module.service_config_folder(CADDY_SERVICE))


def main_config_path(*, config_folder: Path | None = None) -> Path:
	return _config_folder(config_folder) / _MAIN_CONFIG


def site_config_folder(*, config_folder: Path | None = None) -> Path:
	return _config_folder(config_folder) / _GROVEHOST_MACHINE_ENTRY_POINT_SITE_CONFIG_FOLDER


# ---------------------------------------------------------------------------
# What the install writes beside Caddy's config
# ---------------------------------------------------------------------------

def machine_files(orchard: Path, *, user: str, system_folder: Path | None = None) -> list[dict]:
	# Caddy sees the `@Orchard` and only reads it. Each `@GroveHost Program` sees its own
	# `@Grove` alone.
	return [
		operating_system_service_py_module.view_file(
			CADDY_SERVICE,
			title="Caddy",
			orchard=orchard,
			owner="grovehost",
			command=[CADDY_SERVICE, "run", "--config", str(main_config_path())],
			system_folder=system_folder,
		),
		*operating_system_service_py_module.install_files(
			grovehost_program_py_module.service_kind(orchard), user=user, system_folder=system_folder
		),
		operating_system_service_py_module.reader_file(
			"grovehost-site", orchard=orchard, user=user, group=CADDY_SERVICE,
			command=[*py_cli_py_module.LOCAL_PYCLI, "grovehost_site_py_service"],
			system_folder=system_folder,
		),
	]

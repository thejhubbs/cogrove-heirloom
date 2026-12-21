import json
import os
from dataclasses import dataclass, field, replace
from pathlib import Path

import py_bootstrap

import env_file_py_module
import grovehost_machine_entry_point_py_module
import grovehost_program_py_module
import artifact_history_py_module
import mdai_file_py_module
import orchard_py_module
import py_lib_py_module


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
	return Path(__file__).resolve().parent.relative_to(py_bootstrap.GROVE_FOLDER_ROOT)


def _declaration(grove: Path) -> tuple[str, bool]:
	path = grove / _concept_path() / py_lib_py_module.ARTIFACTS_COLLECTOR / _ARTIFACT / f"{_ARTIFACT}.mdai"
	try:
		text = artifact_history_py_module.snapshot(root=grove).read_text(path.relative_to(grove).as_posix())
		if text is None:
			return "", False
		document = mdai_file_py_module.MdaiFile.from_text(text)
		folder = document.get_mdai_heading(_FOLDER_MDAI_BODY_SECTION, required=False)
		asked = document.get_mdai_heading(_PASSWORD_MDAI_BODY_SECTION, required=False) is not None
	# An `@Artifact History` that cannot be read raises `RuntimeError`. Only this
	# `@Grove` is affected, and every other `@Grove` is read as usual.
	except (OSError, ValueError, RuntimeError, mdai_file_py_module.MdaiError) as exc:
		raise _NotServed(f"its declaration cannot be read: {exc}") from None
	return (folder.mdai_heading_body_text if folder is not None else ""), asked


def _link_leaving(folder: Path) -> Path | None:
	for parent, folders, files in os.walk(folder):
		for name in (*folders, *files):
			path = Path(parent) / name
			if path.is_symlink() and not path.resolve().is_relative_to(folder):
				return path
	return None


def _declared_folder(text: str, *, grove: Path) -> Path:
	root = grove.resolve()
	folder = (root / text).resolve()
	# The root holds `.env`, so a `@Grove` shows a folder below it.
	if folder == root or not folder.is_relative_to(root):
		raise _NotServed(f"its folder `{text}` is not inside the `@Grove` and below its root")
	if not folder.is_dir():
		raise _NotServed(f"its folder `{text}` is no folder")
	leaving = _link_leaving(folder)
	if leaving is not None:
		raise _NotServed(f"its folder `{text}` holds a link that leaves it: {leaving.relative_to(folder)}")
	return folder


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
		text, asked = _declaration(grove)
		grovehost_site = replace(grovehost_site, asked=asked)
		folder = _declared_folder(text, grove=grove) if text else page.resolve()
		# A `@GroveHost Site` hides each dotfile, and Caddy reads that rule against
		# every part of the path, those of the `@Orchard` itself among them.
		hidden = next((part for part in folder.parts if part.startswith(".")), None)
		if hidden is not None:
			raise _NotServed(
				f"the path of its folder holds the dot-folder `{hidden}`, which hides every file in it: {folder}"
			)
		if _CADDY_OWN.intersection(str(folder)):
			raise _NotServed(f"the path of its folder holds a quote, a brace, a backslash or a line break: {folder}")
		return replace(grovehost_site, folder=folder, password=_password(grove) if asked else None)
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

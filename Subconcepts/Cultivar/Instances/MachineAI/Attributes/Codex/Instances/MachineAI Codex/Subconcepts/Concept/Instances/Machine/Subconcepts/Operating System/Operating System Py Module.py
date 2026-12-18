import os
import sys
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from platform import freedesktop_os_release, release as platform_release

import py_bootstrap

from concept_py_module import Concept, folder_ancestry
from concept_reference_py_module import CONCEPT_REFERENCE_RE, is_concept_name_shape
from mdai_file_py_module import MdaiError, MdaiFile, MdaiKeyLine


NO_SYSTEM_DETECTED = "no `@Operating System` `@Instance` matches this `@Machine`"
_VARIANT_SUPPORT = "`@External System Wrapper - Support - Variant Supported`"


class OperatingSystemError(RuntimeError):
	pass


@dataclass(frozen=True)
class SystemRecord:
	name: str
	detection: tuple[MdaiKeyLine, ...]
	parent: str | None
	text: str


# A job may ask many times in one process. Cache only the location in this
# `@Grove`, so a change to the declaration or detection tests takes effect at once.
@lru_cache(maxsize=16)
def _location(name: str, *, root: Path) -> Concept:
	return Concept.parse(value=name)


def system_records() -> list[SystemRecord]:
	home = _location("Operating System", root=py_bootstrap.GROVE_FOLDER_ROOT)
	records = _records_in(home.collector("Instances"), parent=None)
	return sorted(records, key=lambda record: record.name)


def _records_in(folder: Path, *, parent: str | None) -> Iterator[SystemRecord]:
	# Where a `@Variant` sits names its parent, so the folders hold what each
	# `@Operating System` is a kind of.
	if not folder.is_dir():
		return
	for child in folder.iterdir():
		spec = child / f"{child.name}.mdai"
		if not spec.is_file():
			continue
		text = spec.read_text(encoding="utf-8")
		doc = MdaiFile.from_text(text)
		yield SystemRecord(
			name=child.name,
			detection=doc.key_block("Detection", required=False) or (),
			parent=parent,
			text=text,
		)
		yield from _records_in(Concept.parse(value=spec).collector("Variants"), parent=child.name)


def release_fields() -> dict[str, str]:
	# The release file is a Linux convention, and an `@Operating System` without one has no field.
	try:
		return freedesktop_os_release()
	except OSError:
		return {}


def kernel_release() -> str:
	# What `uname -r` prints. It reads the same to every process, where a job cron
	# starts holds none of the variables a login session is given.
	return platform_release()


def _holds(
	test: MdaiKeyLine,
	*,
	environ: Mapping[str, str],
	platform: str,
	release: Mapping[str, str],
	kernel: str,
) -> bool:
	kind, value = test.key, test.value
	if kind == "env":
		found = environ.get(value)
		return found is not None and str(found).strip() != ""
	if kind == "platform":
		return platform == value
	if kind == "release" and "=" in value:
		key, _, wanted = value.partition("=")
		return release.get(key.strip()) == wanted.strip()
	if kind == "kernel" and value:
		return value.casefold() in kernel.casefold()
	written = f"{kind} {value}".rstrip()
	raise ValueError(f"unknown detection test {written!r}")


def resolve_systems(
	records: list[SystemRecord],
	*,
	environ: Mapping[str, str],
	platform: str,
	release: Mapping[str, str],
	kernel: str,
) -> tuple[list[SystemRecord], list[str]]:
	warnings: list[str] = []
	matched: list[SystemRecord] = []
	for record in records:
		# An `@Operating System` `@Instance` with no test is reached only through a `@Variant` of it.
		if not record.detection:
			continue
		try:
			holds = all(
				_holds(
					test,
					environ=environ,
					platform=platform,
					release=release,
					kernel=kernel,
				)
				for test in record.detection
			)
		except ValueError as exc:
			warnings.append(f"{record.name}: {exc}")
			continue
		if holds:
			matched.append(record)
	by_name = {record.name: record for record in records}
	carried: list[SystemRecord] = []
	for record in matched:
		step: SystemRecord | None = record
		while step is not None and step not in carried:
			carried.append(step)
			step = by_name.get(step.parent) if step.parent else None
	if not matched:
		warnings.append(NO_SYSTEM_DETECTED)
	return carried, warnings


def this_system() -> str:
	carried, warnings = resolve_systems(
		system_records(),
		environ=os.environ,
		platform=sys.platform,
		release=release_fields(),
		kernel=kernel_release(),
	)
	# A Linux distribution with no entry of its own still belongs to the Unix family.
	if not carried:
		if sys.platform == "linux" and warnings == [NO_SYSTEM_DETECTED]:
			return "Unix OS"
		raise OperatingSystemError(", ".join(warnings))
	parents = {record.parent for record in carried}
	leaves = [record.name for record in carried if record.name not in parents]
	if len(leaves) != 1:
		raise OperatingSystemError(f"Cannot choose one `@Operating System` from {', '.join(leaves)}")
	return leaves[0]


def _supported_root() -> str:
	home = _location("Operating System", root=py_bootstrap.GROVE_FOLDER_ROOT)
	try:
		support = MdaiFile.from_path(home.to_file_path()).get_mdai_heading("Support")
	except (OSError, MdaiError) as error:
		raise OperatingSystemError("Cannot read `@Operating System - Support`") from error
	kind, _, declaration = support.mdai_heading_body_text.partition("\n")
	if kind != _VARIANT_SUPPORT:
		raise OperatingSystemError(f"`@Operating System - Support` must begin with {_VARIANT_SUPPORT}")
	names = CONCEPT_REFERENCE_RE.findall(declaration)
	if len(names) != 1 or not is_concept_name_shape(names[0]):
		raise OperatingSystemError("`@Operating System - Support` must name one family")
	root = names[0]
	if not (home.collector("Instances") / root / f"{root}.mdai").is_file():
		raise OperatingSystemError(f"`@Operating System - Support` must name a family head, found {root}")
	return root


def way_here[Way](ways: Mapping[str, Way | None], *, job: str) -> Way:
	system = this_system()
	root = _supported_root()
	way = ways.get(system)
	if way is None:
		raise OperatingSystemError(f"`@{system}` has no way to {job}")
	member = _location(system, root=py_bootstrap.GROVE_FOLDER_ROOT)
	if folder_ancestry(member.to_folder_path().parts)[0] != root:
		raise OperatingSystemError(f"`@{system}` falls outside the supported family of `@{root}`")
	return way

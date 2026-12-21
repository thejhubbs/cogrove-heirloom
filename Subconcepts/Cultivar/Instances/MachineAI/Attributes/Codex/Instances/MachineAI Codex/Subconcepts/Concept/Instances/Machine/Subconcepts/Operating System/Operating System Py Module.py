import os
import sys
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from platform import freedesktop_os_release, release as platform_release

import py_bootstrap

import artifact_history_py_module
import install_what_arrived_py_module
import py_lib_py_module
from concept_py_module import Concept, folder_ancestry
from concept_reference_py_module import CONCEPT_REFERENCE_RE, is_concept_name_shape
from mdai_file_py_module import MdaiError, MdaiFile, MdaiKeyLine


NO_SYSTEM_DETECTED = "no `@Operating System` `@Instance` matches this `@Machine`"


class OperatingSystemError(RuntimeError):
	pass


@dataclass(frozen=True)
class SystemRecord:
	name: str
	detection: tuple[MdaiKeyLine, ...]
	parent: str | None
	text: str


# A feature may ask many times in one process. Cache only the location in this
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
	if not carried:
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
	names = CONCEPT_REFERENCE_RE.findall(support.mdai_heading_body_text)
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


# ---------------------------------------------------------------------------
# The local declarations of the systems detected here
# ---------------------------------------------------------------------------

def _contents(template: Path, *, title: str) -> str:
	body = MdaiFile.from_path(template).get_mdai_heading("Format").mdai_heading_body_text
	if not body.startswith("```mdai\n") or not body.endswith("\n```"):
		raise OperatingSystemError(f"{template} needs one mdai fence under Format")
	text = body.removeprefix("```mdai\n").removesuffix("```")
	file = MdaiFile.from_text(text)
	if file.mdai_file_title != title or not file.mdai_body_sections:
		raise OperatingSystemError(f"{template} needs the title {title} and a body")
	return text


def file_artifacts() -> dict:
	root = py_bootstrap.GROVE_FOLDER_ROOT
	family = _supported_root()
	records = {record.name: record for record in system_records()}
	detected = [this_system()]
	while parent := records[detected[-1]].parent:
		detected.append(parent)
	if detected[-1] != family:
		raise OperatingSystemError(f"`@{detected[0]}` falls outside the supported family of `@{family}`")

	# Read the templates before changing any file. The others get stubs even
	# where an earlier checkout still has the declarations of another machine.
	before = artifact_history_py_module.snapshot(root=root)
	work = py_lib_py_module.is_work_grove(root=root)
	changes: dict[str, bytes] = {}
	for name in records:
		folder = _location(name, root=root).to_folder_path()
		if folder_ancestry(folder.parts)[0] != family:
			continue
		title = f"{name} Artifact"
		path = folder / py_lib_py_module.ARTIFACTS_COLLECTOR / title / f"{title}.mdai"
		template = folder / f"{name} File Template.mdai"
		text = _contents(template, title=title) if name in detected else MdaiFile.create(mdai_file_title=title).render()
		rel = path.relative_to(root).as_posix()
		data = text.encode("utf-8")
		if before.read_bytes(rel) == data:
			continue
		# A resumed installation can find the copies it wrote before it
		# stopped. A work folder keeps the original snapshot throughout.
		if work and path.is_file() and not path.is_symlink() and path.read_bytes() == data:
			continue
		changes[rel] = data
	if changes:
		artifact_history_py_module.save_changes(
			changes, message="File local operating system requirements", root=root, expected=before
		)
	return {"detected": detected, "written": list(changes)}


def install() -> list[dict]:
	result = file_artifacts()
	return [install_what_arrived_py_module.step(
		"operating system", command_line="pycli operating_system_py_script",
		state=install_what_arrived_py_module.DONE if result["written"] else install_what_arrived_py_module.NOT_NEEDED,
		**result,
	)]

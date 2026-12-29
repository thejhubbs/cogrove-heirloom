import os
import sys
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from platform import freedesktop_os_release, release as platform_release

import artifact_history_py_module
import install_what_arrived_py_module
import py_lib_py_module
from concept_py_module import folder_ancestry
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


def system_records() -> list[SystemRecord]:
	with py_lib_py_module.one_commit() as source:
		home = source.named("Operating System.mdai").parent
		records = _records_in(home / "Instances", source=source, parent=None)
		return sorted(records, key=lambda record: record.name)


def _records_in(folder: Path, *, source: py_lib_py_module.CommittedFiles, parent: str | None) -> Iterator[SystemRecord]:
	# Each `@Variant` carries the system whose Variants folder holds it.
	prefix = folder.relative_to(source.root).as_posix() + "/"
	for path in source.paths:
		if not path.startswith(prefix):
			continue
		child, _, filename = path.removeprefix(prefix).partition("/")
		if filename != f"{child}.mdai":
			continue
		text = source.read_text(source.root / path)
		doc = MdaiFile.from_text(text)
		yield SystemRecord(
			name=child,
			detection=doc.key_block("Detection", required=False) or (),
			parent=parent,
			text=text,
		)
		yield from _records_in(folder / child / "Variants", source=source, parent=child)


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
	return detected_systems()[0]


def detected_systems() -> list[str]:
	return _detected(system_records())


def _detected(records: list[SystemRecord]) -> list[str]:
	carried, warnings = resolve_systems(
		records,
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
	by_name = {record.name: record for record in carried}
	detected = [leaves[0]]
	while parent := by_name[detected[-1]].parent:
		detected.append(parent)
	return detected


def _supported_root(source: py_lib_py_module.CommittedFiles) -> str:
	try:
		home = source.named("Operating System.mdai")
		support = MdaiFile.from_text(source.read_text(home)).get_mdai_heading("Support")
	except (OSError, MdaiError, RuntimeError, UnicodeError) as error:
		raise OperatingSystemError("Cannot read `@Operating System - Support`") from error
	names = CONCEPT_REFERENCE_RE.findall(support.mdai_heading_body_text)
	if len(names) != 1 or not is_concept_name_shape(names[0]):
		raise OperatingSystemError("`@Operating System - Support` must name one family")
	root = names[0]
	promise_facet = home.parent / "Instances" / root / f"{root}.mdai"
	if promise_facet.relative_to(source.root).as_posix() not in source.paths:
		raise OperatingSystemError(f"`@Operating System - Support` must name a family head, found {root}")
	return root


def way_here[Way](ways: Mapping[str, Way | None], *, job: str) -> Way:
	with py_lib_py_module.one_commit() as source:
		system = this_system()
		root = _supported_root(source)
	way = ways.get(system)
	if way is None:
		raise OperatingSystemError(f"`@{system}` has no way to {job}")
	member = source.named(f"{system}.mdai").parent
	if folder_ancestry(member.parts)[0] != root:
		raise OperatingSystemError(f"`@{system}` falls outside the supported family of `@{root}`")
	return way


# ---------------------------------------------------------------------------
# Requirements for the operating systems detected on this machine
# ---------------------------------------------------------------------------

def _contents(template: Path, *, source: py_lib_py_module.CommittedFiles, title: str) -> str:
	body = MdaiFile.from_text(source.read_text(template)).get_mdai_heading("Format").mdai_heading_body_text
	if not body.startswith("```mdai\n") or not body.endswith("\n```"):
		raise OperatingSystemError(f"{template} needs one mdai fence under Format")
	text = body.removeprefix("```mdai\n").removesuffix("```")
	file = MdaiFile.from_text(text)
	if file.mdai_file_title != title or not file.mdai_body_sections:
		raise OperatingSystemError(f"{template} needs the title {title} and a body")
	return text


def file_artifacts() -> dict:
	with py_lib_py_module.one_commit() as source:
		family = _supported_root(source)
		systems = system_records()
	root = source.root
	detected = _detected(systems)
	if detected[-1] != family:
		raise OperatingSystemError(f"`@{detected[0]}` falls outside the supported family of `@{family}`")

	# Read the templates before changing any file. The others get stubs even
	# where an earlier checkout still has the declarations of another machine.
	before = artifact_history_py_module.snapshot(root=root)
	work = py_lib_py_module.is_work_grove(root=root)
	changes: dict[str, bytes] = {}
	for system in systems:
		name = system.name
		folder = source.named(f"{name}.mdai").parent
		if folder_ancestry(folder.parts)[0] != family:
			continue
		title = f"{name} Artifact"
		path = folder / py_lib_py_module.ARTIFACTS_COLLECTOR / title / f"{title}.mdai"
		template = folder / f"{name} File Template.mdai"
		if name in detected:
			text = _contents(template, source=source, title=title)
		else:
			text = MdaiFile.create(mdai_file_title=title).render()
		rel = path.relative_to(root).as_posix()
		data = text.encode("utf-8")
		if before.read_bytes(rel) == data:
			continue
		# A resumed installation can find the copies it wrote before it
		# stopped. A work folder keeps the original snapshot throughout.
		if work and path.is_file() and path.read_bytes() == data:
			continue
		changes[rel] = data
	if changes:
		artifact_history_py_module.save_changes(
			changes, message="File operating system requirements for this machine", root=root, expected=before
		)
	return {"detected": detected, "written": list(changes)}


def install() -> list[dict]:
	result = file_artifacts()
	return [install_what_arrived_py_module.step(
		"operating system", command_line="pycli operating_system_py_script",
		state=install_what_arrived_py_module.DONE if result["written"] else install_what_arrived_py_module.NOT_NEEDED,
		**result,
	)]

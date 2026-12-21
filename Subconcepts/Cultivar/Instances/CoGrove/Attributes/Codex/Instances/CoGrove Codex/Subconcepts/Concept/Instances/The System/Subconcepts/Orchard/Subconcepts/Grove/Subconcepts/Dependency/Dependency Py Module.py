import re
from dataclasses import dataclass
from pathlib import Path

import py_bootstrap

import heading_hook_py_module
from concept_reference_py_module import CONCEPT_REFERENCE_RE
from mdai_file_py_module import MdaiError, MdaiFile, MdaiHeadingNode


_DEPENDS_ON = "`@Dependency - Provides a Heading Hook - Depends On`"
_KINDS = ("Python Packages", "Npm Packages", "Commands", "Connectors", "IDE Extensions")
_NAMES = {
	"Python Packages": re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?"),
	"Npm Packages": re.compile(r"(?:@[\w~-][\w.~-]*/)?[A-Za-z0-9~][\w.~-]*"),
	"Commands": re.compile(r"[\w+][\w.+-]*"),
}


@dataclass(frozen=True)
class Requirement:
	kind: str
	name: str
	value: str
	path: str


def _key(title: str) -> str:
	return CONCEPT_REFERENCE_RE.sub(r"\1", title).strip().casefold()


def sections(root: Path, *, hook: str) -> list[tuple[str, str, MdaiHeadingNode]]:
	# A caller writing into a second folder must never install the requirements
	# of the first. Each `@Grove` runs its own collector.
	if root.resolve() != py_bootstrap.GROVE_FOLDER_ROOT.resolve():
		raise ValueError(f"Run pycli -C {str(root)!r} in the `@Grove` whose dependencies you want")
	try:
		answers = heading_hook_py_module.collect(hook)
	except (RuntimeError, OSError) as exc:
		raise ValueError(
			f"Could not collect {hook}. Restore Git on PATH and check that git ls-files works here, then retry. {exc}"
		) from exc
	title = hook.rsplit(" - ", 1)[-1].rstrip("`")
	found = []
	for answer in answers:
		path = answer["path"]
		if _key(answer["mdai_heading"]) != _key(title):
			raise ValueError(f"{path} must name the section {title}")
		try:
			document = MdaiFile.from_text(f"# Requirements\n\n---\n\n## {title}\n\n{answer['answer']}\n")
			section = document.get_mdai_heading(title)
		except MdaiError as exc:
			raise ValueError(f"{path} has an invalid {title} section. {exc}") from exc
		found.append((answer["concept"], path, section))
	return found


def requirements(root: Path) -> list[Requirement]:
	kinds = {_key(name): name for name in _KINDS}
	found: list[Requirement] = []
	for _, path, section in sections(root, hook=_DEPENDS_ON):
		if section.mdai_heading_body_text or not section.mdai_headings:
			raise ValueError(f"{path} needs an H3 for each kind of requirement under Depends On")
		seen = set()
		for group in section.mdai_headings:
			kind = kinds.get(_key(group.mdai_heading))
			if group.level != 3 or kind is None or kind in seen:
				raise ValueError(f"{path} has an unexpected or repeated H3 {group.mdai_heading!r}. Use one of {', '.join(_KINDS)}")
			seen.add(kind)
			if group.mdai_heading_body_text or not group.mdai_headings:
				raise ValueError(f"{path} needs one H4 per name under {kind}")
			names = set()
			for child in group.mdai_headings:
				name = child.mdai_heading.strip()
				value = child.mdai_heading_body_text
				if child.level != 4 or child.mdai_headings or not name or (kind in _NAMES and not _NAMES[kind].fullmatch(name)):
					raise ValueError(f"{path} needs an H4 with a valid name under {kind}, got {name!r}")
				if _key(name) in names:
					raise ValueError(f"{path} repeats {name!r} under {kind}")
				names.add(_key(name))
				if value and kind in ("Connectors", "IDE Extensions"):
					raise ValueError(f"{path} must leave {name!r} empty under {kind}")
				found.append(Requirement(kind=kind, name=name, value=value, path=path))
	return found


def declared_names(root: Path, *, section: str) -> dict[str, list[str]]:
	names: dict[str, str] = {}
	paths: dict[str, list[str]] = {}
	for item in requirements(root):
		if item.kind != section:
			continue
		key = item.name.casefold()
		names.setdefault(key, item.name)
		bucket = paths.setdefault(key, [])
		if item.path not in bucket:
			bucket.append(item.path)
	return {names[key]: paths[key] for key in sorted(names)}

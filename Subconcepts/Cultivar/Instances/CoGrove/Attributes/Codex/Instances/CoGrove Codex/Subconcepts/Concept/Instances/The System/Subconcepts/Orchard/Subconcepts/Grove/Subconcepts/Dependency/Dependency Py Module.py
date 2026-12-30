import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

import py_bootstrap

import heading_hook_py_module
from concept_reference_py_module import CONCEPT_REFERENCE_RE
from mdai_file_py_module import MdaiError, MdaiFile, MdaiHeadingNode


_MANAGES = "`@Dependency - Provides a Heading Hook - Manages Dependencies`"


@dataclass(kw_only=True)
class Inspection:
	root: Path
	environ: Mapping[str, str]
	checks: list[dict] = field(default_factory=list)

	def check(self, name: str, *, run: Callable[[], tuple[str, str]], on_error: str = "fail") -> None:
		if not name.strip() or any(item["name"] == name for item in self.checks):
			raise ValueError(f"Empty or duplicate check name {name!r}")
		if on_error not in ("fail", "warn"):
			raise ValueError(f"Invalid severity {on_error!r} for {name}")
		try:
			status, detail = run()
			if status not in ("ok", "warn", on_error) or not isinstance(detail, str):
				raise ValueError(f"{name} returned an invalid status or detail")
		except Exception as exc:
			status, detail = on_error, f"{type(exc).__name__}: {exc}"
		self.checks.append({"name": name, "status": status, "detail": detail})


def inspect_providers(request: Inspection) -> None:
	def respond(section, _):
		heading_hook_py_module.consumer_module(section).manage_dependencies(request)
		return []

	def failure(response):
		who = response.section["concept"] if response.section else "dependency"
		return {"name": f"{who} requirements", "status": "fail", "detail": response.error}

	hook = heading_hook_py_module.Hook(reference=_MANAGES, respond=respond, on_error="fail")
	request.checks.extend(hook.gather(report_error=failure))


DEPENDS_ON = "`@Dependency - Provides a Heading Hook - Depends On`"
_KINDS = ("Python Packages", "Npm Packages", "Commands", "Connectors", "IDE Extensions")
_BY_TITLE = {kind.casefold(): kind for kind in _KINDS}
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


class DeclarationError(ValueError):
	def __init__(self, failures: list[heading_hook_py_module.Response]) -> None:
		self.failures = failures
		super().__init__(" | ".join(_problem(response) for response in failures))


def read_declarations[Result](
	root: Path, *, before: list[heading_hook_py_module.Hook], combine: Callable[[list], Result]
) -> Result:
	# A caller writing into a second folder must never install the requirements
	# of the first. Each `@Grove` runs its own collector.
	if root.resolve() != py_bootstrap.GROVE_FOLDER_ROOT.resolve():
		raise ValueError(f"Run pycli -C {str(root)!r} in the `@Grove` whose dependencies you want")
	report = heading_hook_py_module.run(before=before, operation=combine)
	if report.error is not None:
		raise ValueError(report.error)
	if not report.ok:
		raise DeclarationError([response for response in report.before if response.status == "fail"])
	return report.result


def _problem(response: heading_hook_py_module.Response) -> str:
	if response.section is None:
		return f"Could not collect {response.reference}. Check the hook and that git ls-files works here. {response.error}"
	path = response.section["path"]
	detail = response.error if path in response.error else f"{path}: {response.error}"
	return f"{response.reference}: {detail}"


def section(answer: dict, *, hook: str) -> MdaiHeadingNode:
	title = hook.rsplit(" - ", 1)[-1].rstrip("`")
	path = answer["path"]
	if _key(answer["mdai_heading"]) != _key(title):
		raise ValueError(f"{path} must name the section {title}")
	try:
		document = MdaiFile.from_text(f"# Requirements\n\n---\n\n## {title}\n\n{answer['answer']}\n")
		return document.get_mdai_heading(title)
	except MdaiError as exc:
		raise ValueError(f"{path} has an invalid {title} section. {exc}") from exc


def requirements_in(answer: dict, *, kinds: tuple[str, ...] | None = None) -> list[Requirement]:
	if kinds is not None and (not kinds or any(kind not in _KINDS for kind in kinds)):
		raise ValueError(f"Choose one or more kinds from {', '.join(_KINDS)}")
	path = answer["path"]
	declaration = section(answer, hook=DEPENDS_ON)
	found: list[Requirement] = []
	if declaration.mdai_heading_body_text or not declaration.mdai_headings:
		raise ValueError(f"{path} needs an H3 for each kind of requirement under Depends On")
	seen = set()
	for group in declaration.mdai_headings:
		kind = _BY_TITLE.get(_key(group.mdai_heading))
		if group.level != 3 or kind is None or kind in seen:
			raise ValueError(f"{path} has an unexpected or repeated H3 {group.mdai_heading!r}. Use one of {', '.join(_KINDS)}")
		# An unknown heading could hide a requested kind. Once the heading is
		# known, its entries matter only to callers that asked for that kind.
		if kinds is not None and kind not in kinds:
			continue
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


def requirements(root: Path, *, kinds: tuple[str, ...] | None = None) -> list[Requirement]:
	return read_declarations(
		root,
		before=[heading_hook_py_module.Hook(
			reference=DEPENDS_ON, respond=lambda answer, _: requirements_in(answer, kinds=kinds), on_error="fail",
		)],
		combine=lambda groups: [item for group in groups for item in group],
	)


def declared_names(root: Path, *, section: str) -> dict[str, list[str]]:
	names: dict[str, str] = {}
	paths: dict[str, list[str]] = {}
	for item in requirements(root, kinds=(section,)):
		key = item.name.casefold()
		names.setdefault(key, item.name)
		bucket = paths.setdefault(key, [])
		if item.path not in bucket:
			bucket.append(item.path)
	return {names[key]: paths[key] for key in sorted(names)}

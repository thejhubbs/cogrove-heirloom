import os
import re
from collections.abc import Callable, Iterator, Mapping
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path

import py_bootstrap

import heading_hook_py_module
import py_lib_py_module
from concept_reference_py_module import CONCEPT_REFERENCE_RE
from mdai_file_py_module import MdaiError, MdaiFile, MdaiHeadingNode


_MANAGES = "`@Dependency - Provides a Heading Hook - Manages Dependencies`"


class DependencyError(RuntimeError):
	pass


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


@dataclass(frozen=True, kw_only=True)
class Repair:
	apply: Callable[[ExitStack], dict]
	shared: Callable[[], list[str]] | None = None
	stage: Callable[[], None] | None = None
	changes_packages: bool = False


@dataclass(kw_only=True)
class Installation:
	root: Path
	folder: Path
	heirloom: bool
	repairs: list[Repair] = field(default_factory=list)
	problems: list[str] = field(default_factory=list)
	restart: bool = False

	@cached_property
	def source(self) -> py_lib_py_module.CommittedFiles:
		return py_lib_py_module.CommittedFiles(root=self.root)

	def prepare(self, read: Callable[[], Repair | None]) -> None:
		try:
			repair = read()
			if repair is not None:
				if not isinstance(repair, Repair):
					raise TypeError("Expected a Repair or None")
				self.repairs.append(repair)
		except Exception as exc:
			self.problems.append(str(exc) or type(exc).__name__)


def committed(source: py_lib_py_module.CommittedFiles, *, name: str) -> str:
	try:
		return source.read_text(source.root / name)
	except FileNotFoundError as exc:
		raise DependencyError(f"{name}, which is missing at {source.commit[:12]}") from exc


@contextmanager
def replacing(path: Path, *, folder: Path) -> Iterator[None]:
	# venv launchers keep absolute paths. Build at the final name and put
	# the previous installation back if either package manager refuses.
	previous = folder / ("previous-" + path.name)
	if path.exists() or path.is_symlink():
		path.rename(previous)
	try:
		yield
	except BaseException:
		if path.exists() or path.is_symlink():
			path.rename(folder / ("failed-" + path.name))
		if previous.exists() or previous.is_symlink():
			previous.rename(path)
		raise


_INTRODUCES = re.compile(r"Introduces (.+) Dependencies", re.IGNORECASE)


def declaration_problems() -> list[tuple[str, int, str]]:
	# A missing first line makes a request invisible to collection. Compare
	# the hooks on the actual providers with the sections that need them.
	records = heading_hook_py_module.records()
	providers = {
		record["path"]: record["cultivar"] for record in records
		if record.get("parent_concept") == "Cultivar" and record.get("concept_kind") == "instance"
		and record.get("facet") == "promise_facet"
	}
	problems = []
	managers = set()
	for answer in heading_hook_py_module.collect(_MANAGES):
		path = answer["path"]
		name = answer["concept"]
		if providers.get(path) != name or _key(answer["mdai_heading"]) != "manages dependencies":
			problems.append((path, answer["line"], "Answer Manages Dependencies on the Cultivar's Promise Facet"))
		elif name in managers:
			problems.append((path, answer["line"], f"{name} answers Manages Dependencies more than once"))
		else:
			managers.add(name)

	for record in records:
		path = record["path"]
		text = record.get("text")
		if not path.endswith(".mdai") or not text or record.get("concept") is None:
			continue
		if path not in providers and not any(
			word in text.casefold() for word in ("introduces ", "depends on", "keeps files out of version control")
		):
			continue
		try:
			document = MdaiFile.from_text(text)
			if path in providers:
				name = providers[path]
				title = f"Introduces {name} Dependencies"
				inner = document.get_mdai_heading("Provides a Heading Hook", title, required=False)
				outer = document.get_mdai_heading("Manages Dependencies", required=False)
				if (outer or inner) and name not in managers:
					problems.append((path, (outer or inner).line, f"Start Manages Dependencies with {_MANAGES}"))
				if name in managers and inner is None:
					problems.append((path, 1, f"Provide the heading hook {title}"))
			for section in document.mdai_body_sections:
				title = CONCEPT_REFERENCE_RE.sub(r"\1", section.mdai_heading)
				lines = section.mdai_heading_body_text_lines
				first = lines[0].strip() if lines else ""
				if first.casefold().endswith((
					" - provides a heading hook - depends on`",
					" - provides a heading hook - keeps files out of version control`",
				)):
					problems.append((
						path, section.line,
						f"Move {title} to Introduces <Cultivar> Dependencies before installing. See `@Dependency - Moving Earlier Declarations`",
					))
					continue
				match = _INTRODUCES.fullmatch(title)
				if match:
					name = match[1]
					expected = f"`@{name} - Provides a Heading Hook - Introduces {name} Dependencies`"
					if name not in managers:
						problems.append((path, section.line, f"{name} does not answer Manages Dependencies"))
					elif _key(first) != _key(expected):
						problems.append((path, section.line, f"Start {title} with {expected}"))
		except MdaiError as exc:
			problems.append((path, 1, str(exc)))
	return problems


def manage(request: Inspection | Installation) -> None:
	try:
		problems = [f"{path}:{line}: {detail}" for path, line, detail in declaration_problems()]
	except Exception as exc:
		problems = [f"Could not read {_MANAGES}: {exc}"]
	if problems:
		if isinstance(request, Inspection):
			request.check("dependency declarations", run=lambda: ("fail", " | ".join(problems)))
		else:
			request.problems.extend(problems)

	def respond(section, _):
		heading_hook_py_module.consumer_module(section).manage_dependencies(request)
		return []

	def failure(response):
		who = response.section["concept"] if response.section else "dependency"
		return {"name": f"{who} requirements", "status": "fail", "detail": response.error}

	hook = heading_hook_py_module.Hook(reference=_MANAGES, respond=respond, on_error="fail")
	errors = hook.gather(report_error=failure)
	if isinstance(request, Inspection):
		request.checks.extend(errors)
	else:
		request.problems.extend(f"{error['name']}: {error['detail']}" for error in errors)


def inspect(*, environ: Mapping[str, str] | None = None) -> dict:
	root = py_bootstrap.GROVE_FOLDER_ROOT
	request = Inspection(root=root, environ=os.environ if environ is None else environ)
	with heading_hook_py_module.one_scan():
		manage(request)
	if not request.checks:
		request.check("dependency requirements", run=lambda: ("fail", f"No Cultivar answered {_MANAGES}"))
	return {
		"ok": all(check["status"] != "fail" for check in request.checks),
		"root": str(root),
		"checks": request.checks,
	}


def findings(report: dict) -> list[dict]:
	# A failed check gives a useful answer. A lost or incomplete report cannot
	# tell the caller that everything passed.
	if not isinstance(report, dict) or not isinstance(report.get("ok"), bool):
		raise ValueError("Missing inspection verdict")
	checks = report.get("checks")
	if not isinstance(checks, list) or not checks:
		raise ValueError("Missing inspection checks")
	seen = set()
	found = []
	for check in checks:
		if not isinstance(check, dict) or not isinstance(check.get("name"), str) or not check["name"].strip():
			raise ValueError("Missing check name")
		name = check["name"]
		if name in seen:
			raise ValueError(f"Repeated check {name!r}")
		seen.add(name)
		if check.get("status") not in ("ok", "warn", "fail") or not isinstance(check.get("detail"), str):
			raise ValueError(f"Invalid status or detail for {name!r}")
		if check["status"] != "ok":
			found.append(check)
	if report["ok"] != all(item["status"] != "fail" for item in found):
		raise ValueError("Inspection verdict disagrees with its checks")
	return found


@dataclass(frozen=True)
class Requirement:
	name: str
	value: str
	path: str
	line: int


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


def _group(answer: dict, *, hook: str, kinds: tuple[str, ...], kind: str) -> MdaiHeadingNode | None:
	path = answer["path"]
	declaration = section(answer, hook=hook)
	if declaration.mdai_heading_body_text or not declaration.mdai_headings:
		raise ValueError(f"{path} needs an H3 for each kind of requirement under {declaration.mdai_heading}")
	allowed = {name.casefold() for name in kinds}
	found = None
	for group in declaration.mdai_headings:
		title = _key(group.mdai_heading)
		selected = title == kind.casefold()
		if group.level != 3 or title not in allowed or (selected and found is not None):
			raise ValueError(f"{path} has an unexpected or repeated H3 {group.mdai_heading!r}. Use one of {', '.join(kinds)}")
		if selected:
			found = group
	return found


def read_group[Entry](
	root: Path, *, hook: str, kinds: tuple[str, ...], kind: str,
	read: Callable[[dict, MdaiHeadingNode], list[Entry]],
) -> list[Entry]:
	if kind not in kinds:
		raise ValueError(f"Choose one of {', '.join(kinds)}")

	def respond(answer, _):
		group = _group(answer, hook=hook, kinds=kinds, kind=kind)
		return [] if group is None else read(answer, group)

	return read_declarations(
		root, before=[heading_hook_py_module.Hook(reference=hook, respond=respond, on_error="fail")],
		combine=lambda groups: [item for group in groups for item in group],
	)


def entries(answer: dict, *, group: MdaiHeadingNode, names_only: bool = False) -> list[Requirement]:
	path = answer["path"]
	kind = CONCEPT_REFERENCE_RE.sub(r"\1", group.mdai_heading)
	if group.mdai_heading_body_text or not group.mdai_headings:
		raise ValueError(f"{path} needs one H4 per name under {kind}")
	found = []
	names = set()
	for child in group.mdai_headings:
		name = child.mdai_heading.strip()
		value = child.mdai_heading_body_text
		if child.level != 4 or child.mdai_headings or not name:
			raise ValueError(f"{path} needs an H4 with a valid name under {kind}, got {name!r}")
		if _key(name) in names:
			raise ValueError(f"{path} repeats {name!r} under {kind}")
		names.add(_key(name))
		if value and names_only:
			raise ValueError(f"{path} must leave {name!r} empty under {kind}")
		found.append(Requirement(name=name, value=value, path=path, line=answer.get("line", 1)))
	return found


def named_paths(items: list[Requirement]) -> dict[str, list[str]]:
	names: dict[str, str] = {}
	paths: dict[str, list[str]] = {}
	for item in items:
		key = item.name.casefold()
		names.setdefault(key, item.name)
		bucket = paths.setdefault(key, [])
		if item.path not in bucket:
			bucket.append(item.path)
	return {names[key]: paths[key] for key in sorted(names)}

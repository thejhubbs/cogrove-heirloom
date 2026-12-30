import re
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from pathlib import Path

import py_bootstrap

import heading_hook_py_module
import py_lib_py_module
from concept_reference_py_module import CONCEPT_REFERENCE_RE
from mdai_file_py_module import MdaiError, MdaiFile, MdaiHeadingNode


_MANAGES = "`@Dependency - Provides a Heading Hook - Manages Dependencies`"
_DECLARATIONS = "dependency declarations"
_PROVIDERS = "dependency providers"


class DependencyError(RuntimeError):
	pass


# ---------------------------------------------------------------------------
# What a provider looks after
# ---------------------------------------------------------------------------

@dataclass(frozen=True, kw_only=True)
class Repair:
	# One with nothing to do keeps each default.
	shared: Callable[[], list[str]] = lambda: []
	stage: Callable[[], None] = lambda: None
	apply: Callable[[ExitStack], list[str]] = lambda undo: []
	changes_packages: bool = False


@dataclass(frozen=True, kw_only=True)
class PackageSet:
	name: str
	files: tuple[str, ...]
	choose: Callable[..., None]
	verify: Callable[[Path], None]


@dataclass(frozen=True, kw_only=True)
class Need[Declared]:
	# Inspecting and installing both start from what `read` gives.
	name: str
	check: Callable[[Declared], tuple[str, str]]
	read: Callable[[], Declared] = lambda: None
	prepare: Callable[[Declared, Path], Repair] = lambda declared, folder: Repair()
	packages: PackageSet | None = None


def committed(source: py_lib_py_module.CommittedFiles, *, name: str) -> str:
	try:
		return source.read_text(source.root / name)
	except FileNotFoundError as exc:
		raise DependencyError(f"{name}, which is missing at {source.commit[:12]}") from exc
	except UnicodeDecodeError as exc:
		raise DependencyError(f"Cannot read {name} as UTF-8: {exc}") from exc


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


# ---------------------------------------------------------------------------
# Files an install writes whole
# ---------------------------------------------------------------------------

def stale_files(root: Path, *, expected: dict[str, str]) -> list[str]:
	stale = []
	for name, text in expected.items():
		path = root.resolve() / name
		if path.resolve() != path or (path.exists() and not path.is_file()):
			raise DependencyError(f"{name} must be a regular file in {root}")
		# A checkout may have chosen other line endings.
		if not path.is_file() or path.read_bytes().splitlines() != text.encode("utf-8").splitlines():
			stale.append(name)
	return stale


def _write_files(root: Path, *, expected: dict[str, str], folder: Path) -> list[str]:
	stale = stale_files(root, expected=expected)
	for name in stale:
		ready = folder / name
		ready.parent.mkdir(parents=True, exist_ok=True)
		ready.write_text(expected[name], encoding="utf-8", newline="\n")
		(root / name).parent.mkdir(parents=True, exist_ok=True)
		# An editor can read the file meanwhile. Replace it in one step.
		ready.replace(root / name)
	return stale


def kept_files(root: Path, *, name: str, expected: Callable[[], dict[str, str]], shared: bool = True) -> Need:
	def check(texts: dict[str, str]) -> tuple[str, str]:
		stale = ", ".join(stale_files(root, expected=texts))
		if not stale:
			return "ok", ", ".join(texts) or "no file to keep"
		if shared:
			return "fail", (
				f"{stale} out of date. Run pycli install_dependencies_py_script "
				"in the author's `@Grove` and commit the updated files."
			)
		return "warn", f"{stale} missing or different from what an install writes. Run pycli install_dependencies_py_script to write it."

	def prepare(texts: dict[str, str], folder: Path) -> Repair:
		return Repair(
			shared=lambda: stale_files(root, expected=texts) if shared else [],
			apply=lambda _: _write_files(root, expected=texts, folder=folder),
		)

	return Need(name=name, read=expected, check=check, prepare=prepare)


# ---------------------------------------------------------------------------
# Every provider
# ---------------------------------------------------------------------------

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


def _connected() -> None:
	problems = [f"{path}:{line}: {why}" for path, line, why in declaration_problems()]
	if problems:
		raise DependencyError(
			f"{' | '.join(problems)}. For a request from an earlier release, see `@Dependency - Moving Earlier Declarations`."
		)


def needs(source: py_lib_py_module.CommittedFiles) -> list[Need]:
	names = {_DECLARATIONS, _PROVIDERS}

	def unusable(offered: list[Need]) -> str | None:
		for need in offered:
			if not need.name.strip() or need.name in names:
				return f"Empty or duplicate name {need.name!r}"
			names.add(need.name)
		return None

	providers = heading_hook_py_module.Hook(
		reference=_MANAGES, respond=lambda section, _: heading_hook_py_module.consumer_module(section).needs(source),
		problem=unusable, on_error="fail",
	)
	answers = heading_hook_py_module.run(before=[providers], operation=lambda _: None).before
	found = [need for answer in answers if answer.status == "ok" for need in answer.value]

	def answered() -> None:
		unreachable = [_problem(answer) for answer in answers if answer.status != "ok"]
		if unreachable:
			raise DependencyError(" | ".join(unreachable))
		if not found:
			raise DependencyError(f"No Cultivar answered {_MANAGES}")

	return [
		Need(name=_DECLARATIONS, read=_connected, check=lambda _: ("ok", "every request reaches its provider")),
		Need(name=_PROVIDERS, read=answered, check=lambda _: ("ok", "every provider answers")),
		*found,
	]


def _checked(need: Need) -> dict:
	try:
		status, detail = need.check(need.read())
		if status not in ("ok", "warn", "fail") or not isinstance(detail, str):
			raise ValueError(f"{need.name} returned an invalid status or detail")
	except DependencyError as exc:
		status, detail = "fail", str(exc)
	except Exception as exc:
		status, detail = "fail", f"{type(exc).__name__}: {exc}"
	return {"name": need.name, "status": status, "detail": detail}


def inspect() -> dict:
	source = py_lib_py_module.CommittedFiles()
	with heading_hook_py_module.one_scan():
		checks = [_checked(need) for need in needs(source)]
	return {"ok": all(check["status"] != "fail" for check in checks), "root": str(source.root), "checks": checks}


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


# ---------------------------------------------------------------------------
# Reading declarations
# ---------------------------------------------------------------------------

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

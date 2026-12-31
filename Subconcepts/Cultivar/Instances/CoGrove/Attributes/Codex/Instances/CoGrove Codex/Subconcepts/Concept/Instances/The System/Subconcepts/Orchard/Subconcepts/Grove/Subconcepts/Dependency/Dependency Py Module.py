import fcntl
import time
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import TextIO

import py_bootstrap

import heading_hook_py_module
import py_lib_py_module
from concept_reference_py_module import CONCEPT_REFERENCE_RE
from mdai_file_py_module import MdaiError, MdaiFile, MdaiHeadingNode, normalize_mdai_heading


_MANAGES = "`@Dependency - Provides a Heading Hook - Manages Dependencies`"
_DECLARATIONS = "dependency declarations"
_PROVIDERS = "dependency providers"


class DependencyError(RuntimeError):
	pass


# ---------------------------------------------------------------------------
# Packages in use
# ---------------------------------------------------------------------------

_CHANGE_SECONDS = 30
_CHANGING = "The packages in this folder are changing. Try again after installation."


@dataclass(frozen=True, kw_only=True)
class PackageSet:
	name: str
	files: tuple[str, ...]
	choose: Callable[..., None]
	problem: Callable[[Path], str | None]

	@contextmanager
	def using(self, root: Path | None = None) -> Iterator[Callable[[], bool]]:
		root = py_bootstrap.GROVE_FOLDER_ROOT if root is None else root
		# Keep the installation still from the first comparison through the last
		# import. A service needs to know when to finish and let the writer in.
		with _package_locks(root) as (notice, users):
			def changing() -> bool:
				try:
					fcntl.flock(notice, fcntl.LOCK_SH | fcntl.LOCK_NB)
				except BlockingIOError:
					return True
				fcntl.flock(notice, fcntl.LOCK_UN)
				return False

			try:
				fcntl.flock(users, fcntl.LOCK_SH | fcntl.LOCK_NB)
			except BlockingIOError:
				raise DependencyError(_CHANGING) from None
			if changing():
				raise DependencyError(_CHANGING)
			self._verify(root)
			yield changing

	def _verify(self, root: Path) -> None:
		try:
			problem = self.problem(root)
		except ValueError as exc:
			raise DependencyError(str(exc)) from exc
		if problem:
			raise DependencyError(f"{problem}. Run pycli install_dependencies_py_script.")


@contextmanager
def changing_packages(root: Path) -> Iterator[None]:
	# Announce first so a steady stream of new calls cannot hold up the
	# change. Closing either file releases its lock, even on a failed install.
	with _package_locks(root) as locks:
		until = time.monotonic() + _CHANGE_SECONDS
		for lock in locks:
			while True:
				try:
					fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
					break
				except BlockingIOError:
					if time.monotonic() >= until:
						raise DependencyError(
							"Packages are still in use. Let the running calls finish and try again."
						) from None
					time.sleep(0.05)
		yield


@contextmanager
def _package_locks(root: Path) -> Iterator[tuple[TextIO, TextIO]]:
	# A program of an earlier commit can still be running. It knows the locks by these names.
	cache = root / ".cache"
	cache.mkdir(parents=True, exist_ok=True)
	with (cache / "packages-changing").open("a") as notice, (cache / "packages-in-use").open("a") as users:
		yield notice, users


# ---------------------------------------------------------------------------
# What a provider looks after
# ---------------------------------------------------------------------------

@dataclass(frozen=True, kw_only=True)
class Repair:
	shared: Callable[[], list[str]] = lambda: []
	stage: Callable[[], None] = lambda: None
	apply: Callable[[ExitStack], list[str]] = lambda undo: []
	changes_packages: bool = False


@dataclass(frozen=True, kw_only=True)
class Need[Declared]:
	name: str
	check: Callable[[Declared], tuple[str, str]]
	read: Callable[[], Declared] = lambda: None
	prepare: Callable[[Declared, Path], Repair] = lambda declared, folder: Repair()
	packages: PackageSet | None = None


def committed(source: py_lib_py_module.CommittedFiles, *, name: str) -> str:
	try:
		return source.read_text(source.root / name)
	except FileNotFoundError as exc:
		raise DependencyError(f"{name} is missing at {source.commit[:12]}") from exc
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
# Files whose whole text a provider can give
# ---------------------------------------------------------------------------

def stale_files(root: Path, *, expected: dict[str, str]) -> list[str]:
	stale = []
	for name, text in expected.items():
		path = root.resolve() / name
		if path.resolve() != path or (path.exists() and not path.is_file()):
			raise DependencyError(f"{name} must be a regular file in {root}")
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

def cultivar_answers(hook: str) -> tuple[list[tuple[dict, dict | None]], list[tuple[str, int, str]]]:
	facets = {
		record["path"]: record for record in heading_hook_py_module.records()
		if record.get("parent_concept") == "Cultivar" and record.get("concept_kind") == "instance"
		and record.get("facet") == "promise_facet"
	}
	title = _title(hook)
	answers = {}
	problems = []
	for answer in heading_hook_py_module.collect(hook):
		path = answer["path"]
		if path not in facets:
			problems.append((path, answer["line"], f"Answer {title} on the Cultivar's Promise Facet"))
		elif path in answers:
			problems.append((path, answer["line"], f"{answer['concept']} answers {title} more than once"))
		else:
			answers[path] = answer
	return [(facet, answers.get(path)) for path, facet in facets.items()], problems


def declaration_problems() -> list[tuple[str, int, str]]:
	facets, problems = cultivar_answers(_MANAGES)
	for facet, answer in facets:
		cultivar = facet["cultivar"]
		offered = MdaiFile.from_text(facet["text"]).get_mdai_heading(
			"Provides a Heading Hook", f"Introduces {cultivar} Dependencies", required=False,
		)
		if offered is not None and answer is None:
			problems.append((facet["path"], offered.line, f"Nobody reads these requests until {cultivar} answers {_MANAGES}"))
	return problems


def _connected() -> None:
	problems = [
		f"{path}:{line}: {why}" for path, line, why in [*heading_hook_py_module.disconnected(), *declaration_problems()]
	]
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


class DeclarationError(ValueError):
	def __init__(self, failures: list[heading_hook_py_module.Response]) -> None:
		self.failures = failures
		super().__init__(" | ".join(_problem(response) for response in failures))


def _problem(response: heading_hook_py_module.Response) -> str:
	if response.section is None:
		return f"Could not collect {response.reference}. Check the hook and that git ls-files works here. {response.error}"
	path = response.section["path"]
	detail = response.error if path in response.error else f"{path}: {response.error}"
	return f"{response.reference}: {detail}"


def _title(hook: str) -> str:
	return hook.rsplit(" - ", 1)[-1].rstrip("`")


def _section(answer: dict, *, hook: str) -> MdaiHeadingNode:
	title = _title(hook)
	path = answer["path"]
	if normalize_mdai_heading(answer["mdai_heading"]) != normalize_mdai_heading(title):
		raise ValueError(f"{path} must name the section {title}")
	try:
		document = MdaiFile.from_text(f"# Requirements\n\n---\n\n## {title}\n\n{answer['answer']}\n")
		return document.get_mdai_heading(title)
	except MdaiError as exc:
		raise ValueError(f"{path} has an invalid {title} section. {exc}") from exc


def group(answer: dict, *, hook: str, kinds: tuple[str, ...], kind: str) -> MdaiHeadingNode | None:
	path = answer["path"]
	section = _section(answer, hook=hook)
	if section.mdai_heading_body_text or not section.mdai_headings:
		raise ValueError(f"{path} needs an H3 for each kind of requirement under {section.mdai_heading}")
	allowed = {name.casefold() for name in kinds}
	found = None
	for heading in section.mdai_headings:
		title = normalize_mdai_heading(heading.mdai_heading)
		selected = title == kind.casefold()
		if heading.level != 3 or title not in allowed or (selected and found is not None):
			raise ValueError(f"{path} has an unexpected or repeated H3 {heading.mdai_heading!r}. Use one of {', '.join(kinds)}")
		if selected:
			found = heading
	return found


def read_group[Entry](
	root: Path, *, hook: str, kinds: tuple[str, ...], kind: str,
	read: Callable[[dict, MdaiHeadingNode], list[Entry]],
) -> list[Entry]:
	if kind not in kinds:
		raise ValueError(f"Choose one of {', '.join(kinds)}")
	# A caller writing into a second folder must never install the requirements
	# of the first. Each `@Grove` runs its own collector.
	if root.resolve() != py_bootstrap.GROVE_FOLDER_ROOT.resolve():
		raise ValueError(f"Run pycli -C {str(root)!r} in the `@Grove` whose dependencies you want")

	def respond(answer: dict, _) -> list[Entry]:
		selected = group(answer, hook=hook, kinds=kinds, kind=kind)
		return [] if selected is None else read(answer, selected)

	report = heading_hook_py_module.run(
		before=[heading_hook_py_module.Hook(reference=hook, respond=respond, on_error="fail")],
		operation=lambda answers: answers,
	)
	if not report.ok:
		raise DeclarationError([response for response in report.before if response.status == "fail"])
	return [item for items in report.result for item in items]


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
		if normalize_mdai_heading(name) in names:
			raise ValueError(f"{path} repeats {name!r} under {kind}")
		names.add(normalize_mdai_heading(name))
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

import fcntl
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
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
# One thing wrong with a commit: its file, a line of it, and what is wrong there. Only a text without a line names the file.
Problem = tuple[str, int | None, str]


class DependencyError(RuntimeError):
	pass


class DeclarationError(DependencyError):
	def __init__(self, problems: list[Problem], *, advice: str = "") -> None:
		self.problems = problems
		said = " | ".join(why if line is None else f"{path}:{line}: {why}" for path, line, why in problems)
		super().__init__(f"{said}. {advice}" if advice else said)


def unresolved(file: str, *, problem: str, choice: str, taken_out: Sequence[str] = ()) -> DeclarationError:
	# What no page asks for can still be in use, like the line that keeps a private file out of a commit.
	lost = f"Writing it again takes out {', '.join(taken_out)}, so first ask on a page for whatever is still needed. " if taken_out else ""
	return DeclarationError([(
		file, None, f"{problem}. {lost}Have the author run pycli install_dependencies_py_script --resolve {choice} "
		"and commit what it writes with the pages that ask for it.",
	)])


# ---------------------------------------------------------------------------
# Packages in use
# ---------------------------------------------------------------------------

_CHANGE_SECONDS = 30
_CHANGING = "The packages in this folder are changing. Try again after installation."


@dataclass(frozen=True, kw_only=True)
class PackageSet:
	folder: str
	lockfile: str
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
		if problem := self.problem(root):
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

# Puts what was prepared in its place and names what changed.
Repair = Callable[[], list[str]]


@dataclass(frozen=True, kw_only=True)
class Need[Declared]:
	name: str
	# The commit. `read` refuses one that cannot be read or does not fit itself.
	# `resolve` gives the text of each file an author commits, and `choice` is their word for it after `--resolve`.
	read: Callable[[], Declared] = lambda: None
	choice: str | None = None
	resolve: Callable[[Path], dict[str, str]] = lambda folder: {}
	# This copy. `prepare` gives a repair where the copy lacks what the commit asks for.
	check: Callable[[Declared], tuple[str, str]] = lambda declared: ("ok", "the commit has it right")
	prepare: Callable[[Declared, Path], Repair | None] = lambda declared, folder: None
	packages: PackageSet | None = None


def committed(source: py_lib_py_module.CommittedFiles, *, name: str) -> str:
	try:
		return source.read_text(source.root / name)
	except FileNotFoundError as exc:
		raise DeclarationError([(name, None, f"{name} is missing at {source.commit[:12]}")]) from exc
	except UnicodeDecodeError as exc:
		raise DeclarationError([(name, None, f"Cannot read {name} as UTF-8: {exc}")]) from exc


# ---------------------------------------------------------------------------
# A file that follows from the declarations
# ---------------------------------------------------------------------------

def shared_file(
	source: py_lib_py_module.CommittedFiles, *, file: str, text: Callable[[str], str], choice: str = "files",
	names: Callable[[str], list[str]] = lambda text: [],
) -> Need:
	# `text` is given what the file holds, because lines beside the declared ones can be its author's own.
	def read() -> None:
		held = committed(source, name=file) if file in source.paths else ""
		if (asked := text(held)) != held:
			kept = names(asked)
			raise unresolved(
				file, problem=f"{file} is out of step with the declarations", choice=choice,
				taken_out=[name for name in names(held) if name not in kept],
			)

	def resolve(_: Path) -> dict[str, str]:
		try:
			held = (source.root / file).read_text(encoding="utf-8")
		except (FileNotFoundError, UnicodeDecodeError):
			held = ""
		return {file: text(held)}

	return Need(name=file, read=read, choice=choice, resolve=resolve)


def kept_file(source: py_lib_py_module.CommittedFiles, *, file: str, text: Callable[[], str]) -> Need:
	path = source.root.resolve() / file

	def in_place(expected: str) -> bool:
		# A file the commit holds belongs to its author.
		if file in source.paths:
			return True
		if path.resolve() != path or path.is_dir():
			raise DependencyError(f"{file} must be a regular file in {source.root}")
		return path.is_file() and path.read_bytes() == expected.encode("utf-8")

	def check(expected: str) -> tuple[str, str]:
		if in_place(expected):
			return "ok", "in place"
		return "warn", "missing or different from what an install writes. Run pycli install_dependencies_py_script."

	def prepare(expected: str, _: Path) -> Repair:
		def write() -> list[str]:
			# A repair before this one can have replaced the folder around the file.
			if in_place(expected):
				return []
			py_lib_py_module.write_whole(path, text=expected)
			return [file]

		return write

	return Need(name=file, read=text, check=check, prepare=prepare)


# ---------------------------------------------------------------------------
# Every provider
# ---------------------------------------------------------------------------

def cultivar_answers(hook: str) -> tuple[list[tuple[dict, dict | None]], list[Problem]]:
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


def _connected() -> None:
	facets, problems = cultivar_answers(_MANAGES)
	problems = [*heading_hook_py_module.disconnected(), *problems]
	for facet, answer in facets:
		cultivar = facet["cultivar"]
		offered = MdaiFile.from_text(facet["text"]).get_mdai_heading(
			"Provides a Heading Hook", f"Introduces {cultivar} Dependencies", required=False,
		)
		if offered is not None and answer is None:
			problems.append((facet["path"], offered.line, f"Nobody reads these requests until {cultivar} answers {_MANAGES}"))
	if problems:
		# A caller that cuts this short shows only one of the places.
		raise DeclarationError(problems, advice=(
			f"Places to settle first: {len(problems)}. "
			"If this came with an update, its steps are under \"Action needed\" in the summary of each `@Landing` that arrived."
		))


def needs(source: py_lib_py_module.CommittedFiles) -> list[Need]:
	names = {_DECLARATIONS, _PROVIDERS}

	def unusable(offered: list[Need]) -> str | None:
		for need in offered:
			if not need.name.strip() or need.name in names:
				return f"Empty or duplicate name {need.name!r}"
			names.add(need.name)
		return None

	answers = heading_hook_py_module.ask(
		_MANAGES, respond=lambda section: heading_hook_py_module.consumer_module(section).needs(source), problem=unusable,
	)
	found = [need for answer in answers if not answer.error for need in answer.value]
	return [Need(name=_DECLARATIONS, read=_connected), Need(name=_PROVIDERS, read=lambda: _refuse_failed(answers)), *found]


def connected_needs(source: py_lib_py_module.CommittedFiles) -> list[Need]:
	requests, providers, *found = needs(source)
	# A file can match every declaration and still look wrong while one of them reaches nobody.
	requests.read()
	providers.read()
	return found


def read_commit(source: py_lib_py_module.CommittedFiles) -> list[tuple[Need, object]]:
	# An install stops at these problems before it changes anything, and the `@Quality Gate` names each on its line.
	declared = []
	problems = []
	for need in connected_needs(source):
		try:
			declared.append((need, need.read()))
		except DeclarationError as exc:
			problems.extend(exc.problems)
	if problems:
		raise DeclarationError(list(dict.fromkeys(problems)))
	return declared


def _checked(need: Need) -> dict:
	try:
		status, detail = need.check(need.read())
		if status not in ("ok", "warn", "fail") or not isinstance(detail, str):
			raise ValueError(f"{need.name} returned an invalid status or detail")
	except (DependencyError, ValueError) as exc:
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


def _refuse_failed(responses: list[heading_hook_py_module.Response]) -> None:
	problems = []
	for response in responses:
		if response.section is None:
			raise DependencyError(
				f"Could not collect {response.reference}. Check the hook and that git ls-files works here. {response.error}"
			)
		if response.error:
			problems.append((response.section["path"], response.section["line"], response.error))
	if problems:
		raise DeclarationError(problems)


def _title(hook: str) -> str:
	return hook.rsplit(" - ", 1)[-1].rstrip("`")


def _section(answer: dict, *, hook: str) -> MdaiHeadingNode:
	title = _title(hook)
	if normalize_mdai_heading(answer["mdai_heading"]) != normalize_mdai_heading(title):
		raise ValueError(f"must name the section {title}")
	try:
		document = MdaiFile.from_text(f"# Requirements\n\n---\n\n## {title}\n\n{answer['answer']}\n")
		return document.get_mdai_heading(title)
	except MdaiError as exc:
		raise ValueError(f"has an invalid {title} section. {exc}") from exc


def group(answer: dict, *, hook: str, kinds: tuple[str, ...], kind: str) -> MdaiHeadingNode | None:
	section = _section(answer, hook=hook)
	if section.mdai_heading_body_text or not section.mdai_headings:
		raise ValueError(f"needs an H3 for each kind of requirement under {section.mdai_heading}")
	allowed = {name.casefold() for name in kinds}
	found = None
	for heading in section.mdai_headings:
		title = normalize_mdai_heading(heading.mdai_heading)
		selected = title == kind.casefold()
		if heading.level != 3 or title not in allowed or (selected and found is not None):
			raise ValueError(f"has an unexpected or repeated H3 {heading.mdai_heading!r}. Use one of {', '.join(kinds)}")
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
		raise DependencyError(f"Run pycli -C {str(root)!r} in the `@Grove` whose dependencies you want")

	def respond(answer: dict) -> list[Entry]:
		selected = group(answer, hook=hook, kinds=kinds, kind=kind)
		return [] if selected is None else read(answer, selected)

	responses = heading_hook_py_module.ask(hook, respond=respond)
	_refuse_failed(responses)
	return [item for response in responses for item in response.value]


def entries(answer: dict, *, group: MdaiHeadingNode, names_only: bool = False) -> list[Requirement]:
	kind = CONCEPT_REFERENCE_RE.sub(r"\1", group.mdai_heading)
	if group.mdai_heading_body_text or not group.mdai_headings:
		raise ValueError(f"needs one H4 per name under {kind}")
	found = []
	names = set()
	for child in group.mdai_headings:
		name = child.mdai_heading.strip()
		value = child.mdai_heading_body_text
		if child.level != 4 or child.mdai_headings or not name:
			raise ValueError(f"needs an H4 with a valid name under {kind}, got {name!r}")
		if normalize_mdai_heading(name) in names:
			raise ValueError(f"repeats {name!r} under {kind}")
		names.add(normalize_mdai_heading(name))
		if value and names_only:
			raise ValueError(f"must leave {name!r} empty under {kind}")
		found.append(Requirement(name=name, value=value, path=answer["path"], line=answer["line"]))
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

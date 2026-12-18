import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

from mdai_file_py_module import MdaiFile


_LEADING_NAME = re.compile(r"[A-Za-z_$][\w$]*")


@dataclass(frozen=True)
class FunctionParameter:
	name: str
	positional: bool = False
	repeatable: bool = False
	required: bool = False
	type: str | None = None
	default: str | None = None


@dataclass(frozen=True)
class FunctionSignature:
	parameters: tuple[FunctionParameter, ...]
	returns: str | None
	hook: bool = False
	call: str | None = None


@dataclass(frozen=True)
class WrapperFinding:
	message: str
	line: int | None = None


def public_surface_findings(executable_module_wrapper: Path, *, public: Iterable[str]) -> list[WrapperFinding]:
	public = set(public)
	entries: list[tuple[str, int | None]] = []
	findings: list[WrapperFinding] = []
	for mdai_body_section in MdaiFile.from_path(executable_module_wrapper).mdai_body_sections:
		mdai_body_section_title = mdai_body_section.mdai_heading.strip()
		if mdai_body_section_title.casefold() == "import":
			continue
		match = _LEADING_NAME.match(mdai_body_section_title.strip("`"))
		if match is None or match.group(0) != mdai_body_section_title:
			findings.append(
				WrapperFinding(
					f"entry `{mdai_body_section_title}` of the `@Executable Module Wrapper` is not a bare name",
					line=mdai_body_section.line,
				)
			)
		entries.append((match.group(0) if match else mdai_body_section_title, mdai_body_section.line))

	findings.extend(
		WrapperFinding(f"`{name}` is public but has no entry on the `@Executable Module Wrapper`")
		for name in sorted(public - {name for name, _ in entries})
	)
	seen: set[str] = set()
	for name, line in entries:
		if name in seen:
			findings.append(WrapperFinding(f"the `@Executable Module Wrapper` has two entries for `{name}`", line=line))
		elif name not in public:
			findings.append(
				WrapperFinding(f"entry `{name}` of the `@Executable Module Wrapper` names nothing public", line=line)
			)
		seen.add(name)
	return findings


def signature_findings(
	executable_module_wrapper: Path,
	*,
	signatures: Mapping[tuple[str, ...], FunctionSignature],
	normalize: Callable[[str], str],
	named_arguments: Callable[[list[str]], list[str]],
) -> list[WrapperFinding]:
	# A signature keys on each `@Mdai Heading` that leads to its entry: the name of a `@Function`
	# that stands alone, or a class and one of its members. A hook has an entry only when one is written.
	document = MdaiFile.from_path(executable_module_wrapper)
	findings: list[WrapperFinding] = []
	for path, signature in signatures.items():
		label = ".".join(path)
		entry = document.get_mdai_heading(*path, required=False)
		if entry is None:
			owner = document.get_mdai_heading(path[0], required=False) if len(path) > 1 else None
			if owner is not None and not signature.hook:
				findings.append(
					WrapperFinding(f"`{label}` is public but has no entry on the `@Executable Module Wrapper`", line=owner.line)
				)
			continue
		findings.extend(
			WrapperFinding(f"`{label}` {finding.message}", line=finding.line)
			for finding in [
				*_entry_signature_findings(entry, signature=signature, normalize=normalize),
				*_use_findings(entry, path=path, signature=signature, named_arguments=named_arguments),
			]
		)
	return findings


def _line(entry, *, path: tuple[str, ...] = ()) -> int | None:
	# The line of the `@Mdai Heading` under `entry` that a finding is about, or else of `entry` itself.
	node = entry.get_mdai_heading(*path, required=False) if path else None
	return (node or entry).line


def _entry_signature_findings(entry, *, signature: FunctionSignature, normalize) -> list[WrapperFinding]:
	arguments_table = entry.mdai_table("Arguments Table", required=False)
	rows = list(arguments_table.rows) if arguments_table is not None else []
	documented = [row.id for row in rows]
	declared = [parameter.name for parameter in signature.parameters]
	if documented != declared:
		return [
			WrapperFinding(
				f"Arguments Table rows are {documented}; the code's parameters are {declared}",
				line=_line(entry, path=("Arguments Table",)),
			)
		]

	def cell(row, *, name: str) -> str | None:
		column = row.column(name)
		if column is None:
			return None
		return normalize(column.value) if column.value else ""

	findings: list[WrapperFinding] = []
	for row, parameter in zip(rows, signature.parameters):
		line = _line(entry, path=("Arguments Table", row.id))
		for flag in ("Positional", "Repeatable", "Required"):
			present = row.column(flag) is not None
			if present != getattr(parameter, flag.lower()):
				state = "marks" if present else "does not mark"
				findings.append(WrapperFinding(f"argument `{parameter.name}` {state} {flag}; the code disagrees", line=line))
		for field, expected in (("Type", parameter.type), ("Default", parameter.default)):
			written = cell(row, name=field)
			if written != expected:
				findings.append(
					WrapperFinding(
						f"argument `{parameter.name}` {field} is {_shown(written)}; the code declares {_shown(expected)}",
						line=line,
					)
				)

	returns = entry.get_mdai_heading("Returns", "Type", required=False)
	written = normalize(returns.mdai_heading_body_text) if returns is not None else None
	if written != signature.returns:
		findings.append(
			WrapperFinding(
				f"Returns Type is {_shown(written)}; the code declares {_shown(signature.returns)}",
				line=_line(entry, path=("Returns",)),
			)
		)
	return findings


_PLACEHOLDER = re.compile(r"<[^<>]+>")


def _use_findings(
	entry,
	*,
	path: tuple[str, ...],
	signature: FunctionSignature,
	named_arguments: Callable[[list[str]], list[str]],
) -> list[WrapperFinding]:
	use = entry.get_mdai_heading("Use", required=False)
	lines = list(use.mdai_heading_body_text_lines) if use is not None else []
	if len(lines) < 3 or not lines[0].startswith("```") or lines[-1] != "```":
		return [WrapperFinding("has no Use block", line=entry.line)]

	# The callee is checked apart from the arguments, so a stale name and a
	# stale argument list are each reported once.
	written = "\n".join(lines[1:-1])
	head = written.split("(", 1)[0]
	findings: list[WrapperFinding] = []
	if not _calls_entry(head, path=path, call=signature.call):
		findings.append(WrapperFinding(f"Use calls `{head}`", line=use.line))
	expected = _use_text(head, parameters=signature.parameters, named_arguments=named_arguments)
	if written != expected:
		findings.append(
			WrapperFinding(f"Use is `{_flat(written)}`; the signature gives `{_flat(expected)}`", line=use.line)
		)
	return findings


def _calls_entry(head: str, *, path: tuple[str, ...], call: str | None) -> bool:
	if call is not None:
		return head == call
	if len(path) == 1:
		return head == path[0]
	owner, member = path[0], path[-1]
	receiver, dot, name = head.rpartition(".")
	return bool(dot) and name == member and (receiver == owner or _PLACEHOLDER.fullmatch(receiver) is not None)


def _use_text(
	head: str,
	*,
	parameters: tuple[FunctionParameter, ...],
	named_arguments: Callable[[list[str]], list[str]],
) -> str:
	arguments = [
		f"<{parameter.name}>..." if parameter.repeatable else f"<{parameter.name}>"
		for parameter in parameters
		if parameter.positional
	]
	arguments.extend(named_arguments([parameter.name for parameter in parameters if not parameter.positional]))
	if not arguments:
		return f"{head}()"
	return f"{head}(\n" + ",\n".join(f"\t{argument}" for argument in arguments) + "\n)"


def _flat(use: str) -> str:
	return " ".join(use.split()).replace("( ", "(").replace(" )", ")")


def _shown(value: str | None) -> str:
	return "absent" if value is None else f"`{value}`"

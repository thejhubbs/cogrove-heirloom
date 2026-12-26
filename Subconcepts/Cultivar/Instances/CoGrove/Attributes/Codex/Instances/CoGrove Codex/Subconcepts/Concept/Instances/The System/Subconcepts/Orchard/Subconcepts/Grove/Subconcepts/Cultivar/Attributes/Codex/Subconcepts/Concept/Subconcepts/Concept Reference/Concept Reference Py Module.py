from dataclasses import dataclass
import io
import re
import tokenize
from pathlib import Path


# A `@Concept Reference` as written: the backtick-bounded `@<name>`.
CONCEPT_REFERENCE_RE = re.compile(r"`@([^`]+)`")

# Each `@Comment` and each string outside an `@Executable Test`. `.mdai` stays on `doc.lint`.
CODE_CONCEPT_REFERENCE_SUFFIXES = (".py", ".ts", ".tsx", ".js", ".mjs", ".toml")

# The ` - ` of `@Concept Reference Standard - Format`, as `\s+-\s+`.
# Only the first one ends the stem, since a
# `@Concept Reference Standard - Format - Heading Path` may carry more,
# and a bare hyphen inside a token (e.g. a synthetic `Foo-Bar` string) has
# no surrounding spaces and never splits. A token carrying no ` - `
# separator is matched whole against the rename map, so it rewrites only
# when the entire token is itself a renamed stem. This is the canonical
# home: `@Concept Py Module` imports `split_stem_mdai_heading`;
# the extension's `MDAI_HEADING_SEP_REGEX` in `@Concept Reference Ts Module`
# mirrors it.
_MDAI_HEADING_SEP_RE = re.compile(r"\s+-\s+")

# The name between the angle brackets of a `@Concept Reference Standard - Format - Placeholder`.
_PLACEHOLDER_NAME_RE = re.compile(r"<([^<>]+)>")


@dataclass
class TextualConceptReference:
	concept_name: str
	status: str
	line: int
	end_line: int | None = None
	start: int | None = None

	def __post_init__(self) -> None:
		if self.end_line is None:
			self.end_line = self.line


def _match_line_span(text: str, *, match: re.Match[str]) -> tuple[int, int]:
	start_line = text.count("\n", 0, match.start()) + 1
	end_at = match.end() - 1 if match.end() > match.start() else match.start()
	end_line = text.count("\n", 0, end_at) + 1
	return start_line, end_line


def check_text_for_concept_references(
	text: str, *, stems: frozenset[str] | set[str]
) -> list[TextualConceptReference]:
	concept_references: list[TextualConceptReference] = []

	# Proper backtick-bounded forms. A capture that contains a newline is
	# one `@Concept Reference` wrapped across lines. That check happens before the
	# stem shape test: the continuation of a `@Comment` carries the next line's
	# marker, which fails the shape whitelist, and would otherwise vanish.
	for match in CONCEPT_REFERENCE_RE.finditer(text):
		name = match.group(1)
		line, end_line = _match_line_span(text, match=match)
		if "\n" in name or "\r" in name:
			concept_references.append(TextualConceptReference(
				concept_name=name,
				status="spans_lines",
				line=line,
				end_line=end_line,
				start=match.start(),
			))
			continue
		stem, _mdai_heading = split_stem_mdai_heading(name)
		if stem in stems:
			concept_references.append(TextualConceptReference(
				concept_name=name,
				status="valid",
				line=line,
				end_line=end_line,
				start=match.start(),
			))
		elif is_concept_name_shape(stem):
			concept_references.append(TextualConceptReference(
				concept_name=name,
				status="broken",
				line=line,
				end_line=end_line,
				start=match.start(),
			))
		elif set(_PLACEHOLDER_NAME_RE.findall(stem)) & stems:
			concept_references.append(TextualConceptReference(
				concept_name=name,
				status="placeholder_stem",
				line=line,
				end_line=end_line,
				start=match.start(),
			))

	# Bare form: at-sign, then a stem, with no surrounding backticks.
	# Longest-first so a multi-word name does not also hit a shorter
	# nested stem. A preceding backtick skips the at-sign inside a
	# proper `@Concept Reference`.
	if stems:
		ordered = sorted(stems, key=len, reverse=True)
		stems_re_pattern = "|".join(re.escape(n) for n in ordered)
		bare_at_re = re.compile(rf"(?<!`)@({stems_re_pattern})")
		for m in bare_at_re.finditer(text):
			line = text.count("\n", 0, m.start()) + 1
			concept_references.append(TextualConceptReference(
				concept_name=m.group(1),
				status="bare_mention",
				line=line,
				start=m.start(),
			))

	return concept_references


# ---------------------------------------------------------------------------
# Test strings
# ---------------------------------------------------------------------------

def _is_test_code_path(rel: str) -> bool:
	return Path(rel).name.endswith(("Test.py", "Test.ts", "Test.tsx"))


def _line_col_offset(lines: list[str], *, point: tuple[int, int]) -> int:
	line, col = point
	return sum(len(lines[i]) for i in range(line - 1)) + col


_PYTHON_STRING_TOKEN_TYPES = frozenset({
	tokenize.STRING,
	tokenize.FSTRING_START,
	tokenize.FSTRING_MIDDLE,
	tokenize.FSTRING_END,
	tokenize.TSTRING_START,
	tokenize.TSTRING_MIDDLE,
	tokenize.TSTRING_END,
})


def _python_string_spans(text: str) -> list[tuple[int, int]]:
	# The text of an f-string or a t-string comes as its own tokens, not as STRING.
	try:
		tokens = list(tokenize.generate_tokens(io.StringIO(text).readline))
	except (tokenize.TokenError, IndentationError, SyntaxError):
		return []
	lines = text.splitlines(keepends=True)
	spans: list[tuple[int, int]] = []
	for tok in tokens:
		if tok.type not in _PYTHON_STRING_TOKEN_TYPES:
			continue
		spans.append((
			_line_col_offset(lines, point=tok.start),
			_line_col_offset(lines, point=tok.end),
		))
	return spans


_JS_REGEX_KEYWORDS = frozenset(
	"return typeof instanceof in of new delete void throw case do else yield await".split()
)


def _js_string_spans(text: str) -> list[tuple[int, int]]:
	# Each `@Comment` stays visible. Strings and template-literal text are dropped
	# so a fixture of an `@Executable Test` can name a stem. `${...}` is code and stays visible.
	spans: list[tuple[int, int]] = []
	length = len(text)

	# A `/` opens a regular expression where an operand is due, as after `=`,
	# `(` or `return`, and divides after a name, a number or a closing bracket.
	# Skipping one keeps a quote mark inside it from opening a string.
	def scan_regex(index: int) -> int | None:
		before = index - 1
		while before >= 0 and text[before] in " \t\r\n":
			before -= 1
		if before >= 0:
			prior = text[before]
			if prior.isalnum() or prior in "_$":
				start = before
				while start > 0 and (text[start - 1].isalnum() or text[start - 1] in "_$"):
					start -= 1
				if text[start:before + 1] not in _JS_REGEX_KEYWORDS:
					return None
			elif prior in ")]}\"'`":
				return None
		in_class = False
		index += 1
		while index < length and text[index] != "\n":
			char = text[index]
			if char == "\\":
				index += 2
				continue
			if char == "[":
				in_class = True
			elif char == "]":
				in_class = False
			elif char == "/" and not in_class:
				index += 1
				while index < length and text[index].isalpha():
					index += 1
				return index
			index += 1
		return None

	def scan_quoted(start: int, *, delim: str) -> int:
		index = start
		while index < length:
			if text[index] == "\\":
				index += 2
				continue
			if text[index] == delim:
				return index + 1
			index += 1
		return length

	def scan_expr(index: int) -> int:
		depth = 1
		while index < length and depth:
			char = text[index]
			nxt = text[index + 1] if index + 1 < length else ""
			if char == "/" and nxt == "/":
				newline = text.find("\n", index)
				index = length if newline < 0 else newline + 1
				continue
			if char == "/" and nxt == "*":
				end = text.find("*/", index + 2)
				index = length if end < 0 else end + 2
				continue
			if char == "/":
				end = scan_regex(index)
				if end is not None:
					index = end
					continue
			if char in ("'", '"'):
				begin = index
				index = scan_quoted(index + 1, delim=char)
				spans.append((begin, index))
				continue
			if char == "`":
				index = scan_template(index + 1)
				continue
			if char == "{":
				depth += 1
			elif char == "}":
				depth -= 1
				if depth == 0:
					return index + 1
			index += 1
		return index

	def scan_template(index: int) -> int:
		part_start = index - 1
		while index < length:
			if text[index] == "\\":
				index += 2
				continue
			if text[index] == "`":
				spans.append((part_start, index + 1))
				return index + 1
			if text[index] == "$" and index + 1 < length and text[index + 1] == "{":
				spans.append((part_start, index))
				index = scan_expr(index + 2)
				part_start = index
				continue
			index += 1
		spans.append((part_start, length))
		return length

	index = 0
	while index < length:
		char = text[index]
		nxt = text[index + 1] if index + 1 < length else ""
		if char == "/" and nxt == "/":
			newline = text.find("\n", index)
			index = length if newline < 0 else newline + 1
			continue
		if char == "/" and nxt == "*":
			end = text.find("*/", index + 2)
			index = length if end < 0 else end + 2
			continue
		if char == "/":
			end = scan_regex(index)
			if end is not None:
				index = end
				continue
		if char in ("'", '"'):
			begin = index
			index = scan_quoted(index + 1, delim=char)
			spans.append((begin, index))
			continue
		if char == "`":
			index = scan_template(index + 1)
			continue
		index += 1
	return spans


def string_spans(text: str, *, rel: str) -> list[tuple[int, int]]:
	if rel.endswith(".py"):
		return _python_string_spans(text)
	return _js_string_spans(text)


def non_concept_reference_spans(text: str, *, rel: str) -> list[tuple[int, int]]:
	if not _is_test_code_path(rel):
		return []
	return string_spans(text, rel=rel)


def split_stem_mdai_heading(name: str) -> tuple[str, str | None]:
	m = _MDAI_HEADING_SEP_RE.search(name)
	if m is None:
		return name, None
	return name[: m.start()], name[m.end():]


# Builds on `split_stem_mdai_heading`. `doc.lint` of `@Mdai File` walks the
# segments against the `@Mdai Heading` tree of the target.
def split_mdai_heading_path(name: str) -> tuple[str, list[str]]:
	stem, mdai_heading = split_stem_mdai_heading(name)
	if mdai_heading is None:
		return stem, []
	return stem, _MDAI_HEADING_SEP_RE.split(mdai_heading)


# ---------------------------------------------------------------------------
# `@Concept - Name` shape + prose matcher
# ---------------------------------------------------------------------------

# The characters `@Concept Standard - Naming Convention - Shape` allows. A
# captured name outside this set is a placeholder shape, not a stem.
_CONCEPT_NAME_SHAPE_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9 \',]*")


def is_concept_name_shape(name: str) -> bool:
	return bool(_CONCEPT_NAME_SHAPE_RE.fullmatch(name))


# ---------------------------------------------------------------------------
# Resolution over each `@System Probe - Record`
# ---------------------------------------------------------------------------

def stem_collisions(
	system_probe_records: list[dict],
) -> dict[str, dict[str, list[str]]]:
	by_stem_cultivar: dict[str, dict[str, list[str]]] = {}
	for system_probe_record in system_probe_records:
		# An `@Asset` keeps the name its tool fixes (`package.json`,
		# `tsconfig.json`, `esbuild.js`, ...), declared in the
		# `@Asset - Assets Table Section` of its `@Concept`. Its stem is no
		# `@Concept` identity claim, so two that share one do not
		# collide -- only a stem that comes from a `@Promise Facet` or another
		# `@Facet` can.
		if system_probe_record.get("facet") == "asset":
			continue
		stem = Path(system_probe_record["path"]).stem
		by_stem_cultivar.setdefault(stem, {}).setdefault(system_probe_record["cultivar"], []).append(
			system_probe_record["path"]
		)
	return {
		stem: {cultivar: sorted(paths) for cultivar, paths in sorted(cultivars.items())}
		for stem, cultivars in sorted(by_stem_cultivar.items())
		if sum(len(paths) for paths in cultivars.values()) > 1
	}


def hyphenated_stems(
	system_probe_records: list[dict],
) -> dict[str, dict[str, list[str]]]:
	by_stem_cultivar: dict[str, dict[str, list[str]]] = {}
	for system_probe_record in system_probe_records:
		if system_probe_record.get("facet") != "promise_facet":
			continue
		stem = Path(system_probe_record["path"]).stem
		if "-" not in stem:
			continue
		by_stem_cultivar.setdefault(stem, {}).setdefault(system_probe_record["cultivar"], []).append(
			system_probe_record["path"]
		)
	return {
		stem: {cultivar: sorted(paths) for cultivar, paths in sorted(cultivars.items())}
		for stem, cultivars in sorted(by_stem_cultivar.items())
	}


def rewrite_concept_references(text: str, *, renames: dict[str, str]) -> tuple[str, int]:
	if not renames:
		return text, 0

	count = 0

	def repl(m: re.Match[str]) -> str:
		nonlocal count
		name = m.group(1)
		sep = _MDAI_HEADING_SEP_RE.search(name)
		stem = name[: sep.start()] if sep else name
		if stem not in renames:
			return m.group(0)
		count += 1
		suffix = name[sep.start():] if sep else ""
		return f"`@{renames[stem]}{suffix}`"

	return CONCEPT_REFERENCE_RE.sub(repl, text), count

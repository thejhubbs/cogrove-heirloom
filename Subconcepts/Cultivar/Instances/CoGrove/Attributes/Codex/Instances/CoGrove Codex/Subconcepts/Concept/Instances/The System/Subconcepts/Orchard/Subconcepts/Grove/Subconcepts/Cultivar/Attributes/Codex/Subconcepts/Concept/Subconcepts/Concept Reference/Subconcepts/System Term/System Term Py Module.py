from dataclasses import dataclass, replace
from functools import lru_cache
import re

import py_bootstrap
from system_probe_py_module import probe_system
import concept_reference_py_module
import mdai_element_py_module
import mdai_file_py_module


# The `@Mdai Body Section - Title` of each bucket, in the order a `@System Term` holds them.
BUCKETS = ("Allows", "Watches", "Forbids")

# `@System Term - Unresolved`: the bucket of a word of the Catch that no line
# of words under `BUCKETS` lists.
UNRESOLVED = "Unresolved"

# `@System Term - Catch`
_CATCH = "Catch"

# `@System Term Standard - Naming Convention`
_NAME_SUFFIX = " as a System Term"

# `@System Term Standard - Line of Words`: quoted words with a comma
# between, and nothing else.
_WORD_LINE_RE = re.compile(r'"[^"]+"(?:\s*,\s*"[^"]+")*')
_QUOTED_RE = re.compile(r'"([^"]+)"')

# What is no prose: a backtick span, a `<code>` element, a slot or a tag in
# angle brackets, and a bare mark with the name after it, as a `<title>`
# writes one. A backtick span may wrap onto the next line, and never crosses
# a blank one.
_NOT_PROSE = r"<code>[^<]*</code>|<[^<>\n]+>|(?<![\w`])@[A-Z][\w']*(?: [A-Z][\w']*)*"
_CODE_SPAN_RE = re.compile(rf"`(?:[^`\n]|\n(?!\s*\n))*`|{_NOT_PROSE}")
_LINE_CODE_SPAN_RE = re.compile(rf"`[^`\n]*`|{_NOT_PROSE}")

# A span that is a `@Concept Reference`, and a span that only holds a name.
_CONCEPT_REFERENCE_SPAN_RE = re.compile(r"(?:`|<code>)[@#]|@")
_SLOT_RE = re.compile(r"<[^<>\n]+>")

_QUOTE_MARKS = "\"“”"

# `@Code Standard - Naming a Concept`: an `@Mdai Heading` that is a name in
# code, and a key with the slot that follows it in a `@File Template`.
_CODE_MDAI_HEADING_RE = re.compile(
	r"[a-z][a-z0-9]*(?:[_-][a-z0-9]+)*|[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)*|[a-z]+(?:[A-Z][a-z0-9]*)+"
)
_KEY_LINE_RE = re.compile(r"[a-z][a-z0-9]*(?:_[a-z0-9]+)* \[")
_CLASS_MDAI_HEADING_RE = re.compile(r"(?:[A-Z][a-z0-9]+){2,}")
_NAME_TOKEN_RE = re.compile(r"\w+")
# Each word of a name in code, between its joints: an underscore, a digit, or
# the capital that opens the next word, as `parseHTTPHeader` holds parse, http and header.
_NAME_PART_RE = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+")


@dataclass(frozen=True)
class SystemTerm:
	name: str
	word: str
	concepts: tuple[str, ...]
	words: tuple[tuple[str, str], ...]
	problems: tuple[str, ...]
	# Each `@Mdai Heading` a line names as a `@Concept`, as its file, then the `@Mdai Heading`.
	declared: tuple[tuple[str, str], ...] = ()
	# The `@Concept - Programmatic Name` of each line of `@System Term - Concepts`, as
	# `@Code Standard - Naming a Concept` names one in code.
	programmatic_names: tuple[str, ...] = ()


@dataclass(frozen=True)
class Mention:
	word: str
	term: str
	bucket: str
	start: int
	end: int
	line: int
	place: str = ""
	quoted: bool = False


def _bucket_mdai_body_section(
	document: mdai_file_py_module.MdaiFile, *, mdai_body_section_title: str
) -> mdai_file_py_module.MdaiHeadingNode | None:
	# The `@Mdai Body Section - Title` of `@System Term - Concepts` holds a `@Concept Reference`,
	# so it is compared with the marking taken off, as a
	# `@Concept Reference Standard - Format - Heading Path` matches it.
	for mdai_body_section in document.mdai_body_sections:
		plain = mdai_body_section.mdai_heading.replace("`", "").replace("@", "").strip()
		if plain.lower() == mdai_body_section_title.lower():
			return mdai_body_section
	return None


def _line_of_words(line: str) -> list[str] | None:
	stripped = line.strip()
	if _WORD_LINE_RE.fullmatch(stripped) is None:
		return None
	return [quoted.strip().lower() for quoted in _QUOTED_RE.findall(stripped)]


def _mdai_body_section_lines(
	document: mdai_file_py_module.MdaiFile, *, mdai_body_section_title: str
) -> tuple[str, ...]:
	mdai_body_section = _bucket_mdai_body_section(document, mdai_body_section_title=mdai_body_section_title)
	return () if mdai_body_section is None else mdai_body_section.mdai_heading_body_text_lines


def read_system_term(document: mdai_file_py_module.MdaiFile) -> SystemTerm:
	name = document.mdai_file_title
	word = name[: -len(_NAME_SUFFIX)] if name.endswith(_NAME_SUFFIX) else name
	word = word.lower()

	concepts: list[str] = []
	declared: list[tuple[str, str]] = []
	programmatic_names: list[str] = []
	mdai_body_section = _bucket_mdai_body_section(document, mdai_body_section_title="Concepts")
	if mdai_body_section is not None:
		for line in mdai_body_section.mdai_heading_body_text_lines:
			match = concept_reference_py_module.CONCEPT_REFERENCE_RE.match(line.strip())
			if match is None:
				continue
			stem, mdai_heading = concept_reference_py_module.split_stem_mdai_heading(
				match.group(1)
			)
			concepts.append(stem)
			programmatic_names.append(
				"_".join(part.lower().replace(" ", "_") for part in match.group(1).split(" - "))
			)
			if mdai_heading:
				declared.append((stem, mdai_heading.split(" - ")[-1]))

	problems: list[str] = []
	caught: list[str] = []
	for line in _mdai_body_section_lines(document, mdai_body_section_title=_CATCH):
		if line.strip().startswith("<!--"):
			continue
		listed = _line_of_words(line)
		if listed is None:
			problems.append(f"{_CATCH} holds a line that is no line of words: {line.strip()}")
			continue
		caught.extend(listed)
	caught = list(dict.fromkeys(caught))
	if word not in caught:
		problems.append(f'"{word}" is missing from {_CATCH}')

	placed: dict[str, str] = {}
	for bucket in BUCKETS:
		for line in _mdai_body_section_lines(document, mdai_body_section_title=bucket):
			for listed in _line_of_words(line) or ():
				earlier = placed.setdefault(listed, bucket)
				if earlier != bucket:
					problems.append(
						f'"{listed}" is listed under {earlier} and under {bucket}'
					)

	# A phrase that holds a word of the Catch is taken before the word inside
	# it. Any other word a line lists is a wording to write, not one to find.
	catch_alone = SystemTerm(
		name=name,
		word=word,
		concepts=(),
		words=tuple((listed, UNRESOLVED) for listed in caught),
		problems=(),
	)
	words = [(listed, placed.get(listed, UNRESOLVED)) for listed in caught]
	for listed, bucket in placed.items():
		if listed in caught:
			continue
		if find_mentions(listed, terms=(catch_alone,)):
			words.append((listed, bucket))
		elif bucket == "Forbids":
			problems.append(
				f'"{listed}" is listed under Forbids, and holds no word of {_CATCH}'
			)

	return SystemTerm(
		name=name,
		word=word,
		concepts=tuple(concepts),
		declared=tuple(declared),
		programmatic_names=tuple(programmatic_names),
		words=tuple(words),
		problems=tuple(problems),
	)


def load_system_terms(
	system_probe_records: list[dict] | None = None,
) -> tuple[SystemTerm, ...]:
	if system_probe_records is None:
		system_probe_records = probe_system()["system_probe_records"]
	terms: list[SystemTerm] = []
	for system_probe_record in system_probe_records:
		if system_probe_record.get("parent_concept") != "System Term":
			continue
		if (
			system_probe_record.get("concept_kind") != "instance"
			or system_probe_record.get("facet") != "spec"
		):
			continue
		# The `@System Probe - Record` already holds the path, so no stem is resolved again.
		terms.append(
			read_system_term(
				mdai_file_py_module.MdaiFile.from_path(
					py_bootstrap.GROVE_FOLDER_ROOT / system_probe_record["path"]
				)
			)
		)
	return tuple(sorted(terms, key=lambda term: term.name))


def _word_pattern(word: str, *, joiner: str) -> str:
	# A word listed in the singular answers for its plural.
	parts = [re.escape(part) for part in word.split()]
	body = joiner.join(parts)
	if (
		len(word) > 2
		and word.endswith("y")
		and word[-2] not in "aeiou"
	):
		body = f"(?:{body}|{body[:-1]}ies)"
	return f"{body}(?:s|es)?"


@lru_cache(maxsize=32)
def _matcher(
	terms: tuple[SystemTerm, ...], *, in_names: bool
) -> tuple[re.Pattern[str], dict[str, str]]:
	# Longest first, so a phrase is taken before the word inside it.
	listed = sorted(
		{word for term in terms for word, _bucket in term.words},
		key=lambda word: (-len(word), word),
	)
	groups = {f"g{index}": word for index, word in enumerate(listed)}
	joiner = r"[\s_]*" if in_names else r"\s+"
	alternation = "|".join(
		f"(?P<{group}>{_word_pattern(word, joiner=joiner)})"
		for group, word in groups.items()
	)
	if not alternation:
		alternation = r"(?!)"
	if in_names:
		# A name holds a word between its own joints: an underscore, a digit,
		# or the capital that opens the next word.
		pattern = (
			rf"(?:(?<![A-Za-z])|(?<=[a-z])(?=[A-Z]))(?i:{alternation})(?![a-z])"
		)
	else:
		# A path, a slot, a bare mark and the flag of a `@Command - Line` each hold a name.
		pattern = (
			rf"(?<![\w@/<])(?<!--)(?i:{alternation})(?:'s|’s)?(?![\w/>]|\.\w)"
		)
	return re.compile(pattern), groups


@lru_cache(maxsize=32)
def _gate(terms: tuple[SystemTerm, ...]) -> re.Pattern[str]:
	# Each place a mention can begin, in any view of the text: a word answers
	# as a name finds it, which every other way of reading the text narrows. A
	# view blanks what stands between two words of a phrase, so a phrase that
	# holds no listed word answers from its first word alone.
	listed = {word for term in terms for word, _bucket in term.words}
	alone = {word for word in listed if " " not in word}
	firsts = sorted({
		re.escape(word.split()[0])
		for word in listed
		if " " in word and not alone.intersection(word.split())
	})
	pattern, _groups = _matcher(terms, in_names=True)
	if not firsts:
		return pattern
	return re.compile(
		rf"{pattern.pattern}|(?:(?<![A-Za-z])|(?<=[a-z])(?=[A-Z]))(?i:{'|'.join(firsts)})(?![a-z])"
	)


def may_mention(text: str, *, terms: tuple[SystemTerm, ...]) -> bool:
	return _gate(tuple(terms)).search(text) is not None


def _names_a_concept(
	text: str, *, start: int, end: int, programmatic_names: tuple[str, ...]
) -> bool:
	# A name that holds the `@Concept - Programmatic Name` of a `@Concept` the term
	# lists, over the whole word, already says which `@Concept` it means, as
	# `command_line` and `run_command_line` say `@Command - Line`. A
	# `@Concept - Programmatic Name` of one word says no more than the word.
	if not re.fullmatch(r"\w+", text[start:end]):
		return False
	left = start
	while left > 0 and (text[left - 1].isalnum() or text[left - 1] == "_"):
		left -= 1
	right = end
	while right < len(text) and (text[right].isalnum() or text[right] == "_"):
		right += 1
	parts = [
		(part.group().lower(), left + part.start(), left + part.end())
		for part in _NAME_PART_RE.finditer(text[left:right])
	]
	for programmatic_name in programmatic_names:
		wanted = programmatic_name.split("_")
		if len(wanted) < 2:
			continue
		for index in range(len(parts) - len(wanted) + 1):
			run = parts[index:index + len(wanted)]
			if run[0][1] > start or run[-1][2] < end:
				continue
			words = [word for word, _start, _end in run]
			# The last word may be in the plural, as `py_cli_commands` is.
			if words[:-1] == wanted[:-1] and words[-1] in (
				wanted[-1], f"{wanted[-1]}s", f"{wanted[-1]}es"
			):
				return True
	return False


def find_mentions(
	text: str,
	*,
	terms: tuple[SystemTerm, ...],
	in_names: bool = False,
) -> list[Mention]:
	pattern, groups = _matcher(tuple(terms), in_names=in_names)
	listings: dict[str, list[tuple[str, str]]] = {}
	for term in terms:
		for word, bucket in term.words:
			listings.setdefault(word, []).append((term.name, bucket))
	programmatic_names = {term.name: term.programmatic_names for term in terms}

	mentions: list[Mention] = []
	for match in pattern.finditer(text):
		start, end = match.span()
		# A constant holds no word that only opens it: the `PR` of `_CULTIVAR`.
		if in_names and match.group().isupper() and re.match(r"[A-Z](?![a-z])", text[end:]):
			continue
		# A word between quote marks is the word itself, named and not used.
		quoted = (
			not in_names
			and start > 0
			and end < len(text)
			and text[start - 1] in _QUOTE_MARKS
			and text[end] in _QUOTE_MARKS
		)
		word = groups[match.lastgroup]
		line = text.count("\n", 0, start) + 1
		for term_name, bucket in listings[word]:
			if in_names and _names_a_concept(
				text, start=start, end=end, programmatic_names=programmatic_names[term_name]
			):
				continue
			mentions.append(Mention(
				word=word,
				term=term_name,
				bucket=bucket,
				start=start,
				end=end,
				line=line,
				quoted=quoted,
			))
	return mentions


def _blank(text: str) -> str:
	return re.sub(r"[^\n]", " ", text)


def mask_code_spans(text: str) -> str:
	return _LINE_CODE_SPAN_RE.sub(lambda span: _blank(span.group(0)), text)


def _covers(spans: list[tuple[int, int]], *, mention: Mention) -> bool:
	return any(start <= mention.start and mention.end <= end for start, end in spans)


def _one_word(text: str, *, mention: Mention) -> bool:
	# In prose, a word its capital alone joins to the next is part of one
	# word, as the Hub of GitHub is. A name in code opens on a small letter,
	# or holds an underscore.
	token = next(
		token.group()
		for token in _NAME_TOKEN_RE.finditer(text)
		if token.start() <= mention.start < token.end()
	)
	before = text[mention.start - 1:mention.start]
	after = text[mention.end:mention.end + 1]
	return (
		(before.isalpha() or after.isalpha()) and token[0].isupper() and "_" not in token
	)


def mentions_beyond_prose(
	text: str,
	*,
	terms: tuple[SystemTerm, ...],
	found: list[Mention],
	code: bool = False,
) -> list[Mention]:
	view = _CODE_SPAN_RE.sub(
		lambda span: _blank(span.group(0))
		if _CONCEPT_REFERENCE_SPAN_RE.match(span.group(0))
		else span.group(0),
		text,
	)
	spans = [span.span() for span in _CODE_SPAN_RE.finditer(view)]
	slots = [slot.span() for slot in _SLOT_RE.finditer(view)]
	whole = {
		(mention.start, mention.word)
		for mention in find_mentions(view.replace("`", " "), terms=terms)
	}
	taken = {index for mention in found for index in range(mention.start, mention.end)}
	mentions: list[Mention] = []
	for mention in find_mentions(view, terms=terms, in_names=True):
		if mention.start in taken or mention.end - 1 in taken:
			continue
		if (
			not code
			and not _covers(spans, mention=mention)
			and _one_word(view, mention=mention)
		):
			continue
		in_slot = _covers(slots, mention=mention)
		mentions.append(replace(
			mention,
			place="backticks" if (mention.start, mention.word) in whole and not in_slot else "name",
		))
	return mentions


def _placed(mention: Mention, *, offset: int, line: int, place: str) -> Mention:
	return replace(
		mention,
		start=mention.start + offset,
		end=mention.end + offset,
		line=line,
		# Inside backticks or a fence, quote marks are the code's own.
		place="quoted" if mention.quoted and place in ("prose", "mdai heading") else place,
	)


def _mdai_heading(line: str) -> str:
	return line.strip().lstrip("#").strip()


def _language_place(line: str, *, place: str) -> str:
	# An `@Mdai Heading` or a key that is a name in code is Code, wherever it is written.
	stripped = line.strip()
	if stripped.startswith("#"):
		return "name" if _CODE_MDAI_HEADING_RE.fullmatch(_mdai_heading(line)) else place
	if place == "mdai fence" and _KEY_LINE_RE.match(stripped):
		return "name"
	return place


def mdai_mentions(
	text: str,
	*,
	terms: tuple[SystemTerm, ...],
	in_names: bool = False,
) -> list[Mention]:
	lines = text.split("\n")
	mdai_file_title = lines[0][2:].strip() if lines[0].startswith("# ") else ""
	# Each entry of an `@Executable Module Wrapper` names an export, and the Type
	# an `@Executable Wrapper` gives is a type: each is Code, however it is spelled.
	module_wrapper = mdai_file_title.endswith(" Module Wrapper")
	wrapper = mdai_file_title.endswith(" Wrapper")
	mdai_heading = ""
	places: list[str] = []
	fenced: list[bool] = []
	open_run = 0
	fence_place = ""
	for index, line in enumerate(lines):
		stripped = line.strip()
		after = mdai_element_py_module.step_fence(line, open_run=open_run)
		if after != open_run:
			if open_run == 0:
				tag = stripped.lstrip("`").strip().lower()
				fence_place = "mdai fence" if tag == "mdai" else "fence"
			places.append("")
			fenced.append(True)
			open_run = after
			continue
		fenced.append(bool(open_run))
		if open_run:
			# The `@Mdai File Title` a fence gives its own content is a name, as a file's is.
			is_mdai_file_title = fence_place == "mdai fence" and stripped.startswith("# ")
			places.append(
				"" if is_mdai_file_title
				else _language_place(line, place=fence_place) if fence_place == "mdai fence"
				else fence_place
			)
		elif not stripped or stripped.startswith("<!--"):
			places.append("")
		elif index == 0 and stripped.startswith("# "):
			# The `@Mdai File Title` is the file's own name.
			places.append("")
		elif stripped.startswith("#"):
			mdai_heading = _mdai_heading(line)
			entry = module_wrapper and stripped.startswith("## ") and mdai_heading.casefold() != "import"
			places.append("name" if entry else _language_place(line, place="mdai heading"))
		else:
			places.append("name" if wrapper and mdai_heading == "Type" else "prose")

	offsets: list[int] = []
	position = 0
	for line in lines:
		offsets.append(position)
		position += len(line) + 1

	outside = "\n".join(
		line if place and not inside else " " * len(line)
		for line, place, inside in zip(lines, places, fenced)
	)
	mentions: list[Mention] = []
	masked = outside
	for span in _CODE_SPAN_RE.finditer(outside):
		masked = masked[: span.start()] + _blank(span.group(0)) + masked[span.end():]
		inner = span.group(0)
		if not inner.startswith("`") or inner[1:2] in ("@", "#"):
			continue
		inner = "`" + mask_code_spans(inner[1:-1]) + "`"
		for mention in find_mentions(inner, terms=terms):
			line = outside.count("\n", 0, span.start() + mention.start) + 1
			mentions.append(
				_placed(mention, offset=span.start(), line=line, place="backticks")
			)
	for mention in find_mentions(masked, terms=terms):
		mentions.append(
			_placed(mention, offset=0, line=mention.line, place=places[mention.line - 1])
		)

	for index, (line, place, inside) in enumerate(zip(lines, places, fenced)):
		if not inside or not place:
			continue
		for mention in find_mentions(mask_code_spans(line), terms=terms):
			mentions.append(
				_placed(mention, offset=offsets[index], line=index + 1, place=place)
			)

	if in_names:
		names = [
			place in ("fence", "name")
			or (place == "mdai heading" and bool(_CLASS_MDAI_HEADING_RE.fullmatch(_mdai_heading(line))))
			for line, place in zip(lines, places)
		]
		# Prose, the prose of an `mdai` fence, and Code are each read apart, so
		# a backtick span of one never closes on a backtick of another.
		kinds = [
			"" if not place else "code" if name else "fence" if inside else "prose"
			for place, name, inside in zip(places, names, fenced)
		]
		found = list(mentions)
		for kind in ("prose", "fence", "code"):
			view = "\n".join(
				line if line_kind == kind else " " * len(line)
				for line, line_kind in zip(lines, kinds)
			)
			mentions += mentions_beyond_prose(
				view, terms=terms, found=found, code=kind == "code"
			)

	# An `@Mdai Heading` that a term names as a `@Concept` declares the word, as
	# the `@Mdai File Title` does.
	declared = {term.name: term.declared for term in terms}
	return sorted(
		(
			mention
			for mention in mentions
			if mention.place != "mdai heading"
			or (mdai_file_title, _mdai_heading(lines[mention.line - 1])) not in declared[mention.term]
		),
		key=lambda mention: (mention.start, mention.term),
	)


def forbidden_mentions(
	text: str, *, terms: tuple[SystemTerm, ...]
) -> list[Mention]:
	# `@System Term - Forbids` is the one `@Mdai Body Section` code can hold a line
	# to: the others take judgment. A fence with no tag says nothing of its
	# language, so what it holds is left to judgment as well.
	return [
		mention
		for mention in mdai_mentions(text, terms=terms)
		if mention.bucket == "Forbids" and mention.place in ("prose", "mdai heading", "mdai fence")
	]

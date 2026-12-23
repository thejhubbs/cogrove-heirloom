from collections import Counter
from dataclasses import replace
import io
import json
import re
import tokenize

import py_bootstrap
import py_lib_py_module
from system_probe_py_module import scan_system_probe_records
import concept_reference_py_module
import mdai_file_py_module
import system_term_py_module


# `@Review a System Term Py Module Wrapper`: the mechanical half of
# `@Review a System Term Skill`. It finds and sorts; it judges nothing.

_CODE_SUFFIXES = (".py", ".ts", ".tsx", ".js", ".mjs")
_TEST_SUFFIXES = ("Test.py", "Test.ts", "Test.tsx")
_PROBE_CACHE_SUFFIX = "Probe Cache Output.mdai"
# Each file a program writes, and no one words.
_GENERATED_NAMES = ("package-lock.json", "requirements.lock", "tsconfig.paths.json")
_SYSTEM_TERM_SUFFIX = " as a System Term.mdai"
_OUTPUT_FOLDER = ".cache/review-a-system-term"
_TEXT_LIMIT = 300

_WORD_RE = re.compile(r"[a-z0-9']+")

# Words of a longer name that say nothing alone.
_SHORT_FORM_STOP = frozenset(
	"a an the of to for and in on is its it up by as at or with into over "
	"from each one new out off all be no not own every that this what how "
	"per run set".split()
)


def _resolve_term(name: str) -> system_term_py_module.SystemTerm:
	plain = name.replace("`", "").lstrip("@").strip()
	for term in system_term_py_module.load_system_terms():
		if plain.lower() in (term.name.lower(), term.word):
			return term
	# A word that has no `@System Term` is its own `@System Term - Catch`, and
	# stands `@System Term - Unresolved`.
	word = plain.lower()
	return system_term_py_module.SystemTerm(
		name=f"{plain.title()} as a System Term",
		word=word,
		concepts=(),
		words=((word, system_term_py_module.UNRESOLVED),),
		problems=(),
	)


def _keep(text: str, *, spans: list[tuple[int, int]]) -> str:
	kept = [" " if char != "\n" else "\n" for char in text]
	for start, end in spans:
		kept[start:end] = text[start:end]
	return "".join(kept)


def _comment_spans(
	text: str, *, rel: str, strings: list[tuple[int, int]]
) -> list[tuple[int, int]]:
	spans: list[tuple[int, int]] = []
	if rel.endswith(".py"):
		lines = text.splitlines(keepends=True)
		starts = [0]
		for line in lines:
			starts.append(starts[-1] + len(line))
		try:
			tokens = list(tokenize.generate_tokens(io.StringIO(text).readline))
		except (tokenize.TokenError, IndentationError, SyntaxError):
			return spans
		for token in tokens:
			if token.type == tokenize.COMMENT:
				spans.append((
					starts[token.start[0] - 1] + token.start[1],
					starts[token.end[0] - 1] + token.end[1],
				))
		return spans
	string_end = dict(strings)
	index, length = 0, len(text)
	while index < length:
		if index in string_end:
			index = max(string_end[index], index + 1)
			continue
		pair = text[index:index + 2]
		if pair == "//":
			newline = text.find("\n", index)
			end = length if newline < 0 else newline
			spans.append((index, end))
			index = end
			continue
		if pair == "/*":
			close = text.find("*/", index + 2)
			end = length if close < 0 else close + 2
			spans.append((index, end))
			index = end
			continue
		index += 1
	return spans


def _code_mentions(
	text: str, *, rel: str, term: system_term_py_module.SystemTerm
) -> list[system_term_py_module.Mention]:
	strings = concept_reference_py_module.string_spans(text, rel=rel)
	comments = _comment_spans(text, rel=rel, strings=strings)
	in_test = rel.endswith(_TEST_SUFFIXES)
	terms = (term,)

	def placed(view: str, *, place: str, in_names: bool = False):
		return [
			replace(mention, place=place)
			for mention in system_term_py_module.find_mentions(
				view, terms=terms, in_names=in_names
			)
		]

	# A template literal is bounded by the backtick a code span is, so its
	# own two are taken off before the spans inside it are masked.
	inner_strings = strings
	if not rel.endswith(".py"):
		inner_strings = [
			(
				start + 1 if text[start:start + 1] == "`" else start,
				end - 1 if text[end - 1:end] == "`" else end,
			)
			for start, end in strings
		]
	comment_text = _keep(text, spans=comments)
	string_text = _keep(text, spans=inner_strings)
	in_comments = placed(
		system_term_py_module.mask_code_spans(comment_text), place="comment"
	)
	in_strings = placed(
		system_term_py_module.mask_code_spans(string_text),
		place="string in test" if in_test else "string",
	)
	name_view = text
	for start, end in strings + comments:
		name_view = (
			name_view[:start]
			+ re.sub(r"[^\n]", " ", name_view[start:end])
			+ name_view[end:]
		)
	# The quote marks around a whole string are its own, so a string that is
	# only the word is a string. In a `@Comment`, the marks give `quoted`.
	return (
		[
			replace(mention, place="quoted") if mention.quoted else mention
			for mention in in_comments
		]
		+ in_strings
		+ placed(name_view, place="name", in_names=True)
		+ system_term_py_module.mentions_beyond_prose(
			comment_text, terms=terms, found=in_comments
		)
		+ system_term_py_module.mentions_beyond_prose(
			string_text, terms=terms, found=in_strings
		)
	)


def _file_rows(
	text: str, *, rel: str, term: system_term_py_module.SystemTerm
) -> list[dict]:
	name = rel.rsplit("/", 1)[-1]
	if name.endswith(_PROBE_CACHE_SUFFIX) or name in _GENERATED_NAMES:
		return []
	# Most files never write the word, and one search says so before each slower read.
	if not system_term_py_module.may_mention(text, terms=(term,)):
		return []
	if rel.endswith(mdai_file_py_module.MDAI_SUFFIX):
		mentions = system_term_py_module.mdai_mentions(
			text, terms=(term,), in_names=True
		)
		if name.endswith(_SYSTEM_TERM_SUFFIX):
			# This skips the lists in a `@System Term` and any other match between marks here.
			mentions = [mention for mention in mentions if not mention.quoted]
		if py_lib_py_module.is_artifact_path(rel):
			mentions = [replace(mention, place="artifact") for mention in mentions]
	elif rel.endswith(_CODE_SUFFIXES):
		mentions = _code_mentions(text, rel=rel, term=term)
	else:
		found = system_term_py_module.find_mentions(
			system_term_py_module.mask_code_spans(text), terms=(term,)
		)
		mentions = [
			replace(mention, place="quoted" if mention.quoted else "plain file")
			for mention in found
		] + system_term_py_module.mentions_beyond_prose(
			text, terms=(term,), found=found
		)
	lines = text.split("\n")
	return [
		{
			"path": rel,
			"line": mention.line,
			"place": mention.place,
			"word": mention.word,
			"bucket": mention.bucket,
			"text": lines[mention.line - 1].strip()[:_TEXT_LIMIT],
		}
		for mention in sorted(mentions, key=lambda mention: mention.start)
	]


def list_mentions(term: system_term_py_module.SystemTerm) -> list[dict]:
	rows: list[dict] = []
	for path in sorted(py_lib_py_module.listed_files()):
		if not path.is_file():
			continue
		rel = py_lib_py_module.grove_path(path)
		try:
			text = path.read_text(encoding="utf-8")
		except (UnicodeDecodeError, OSError):
			continue
		rows.extend(_file_rows(text, rel=rel, term=term))
	return rows


def _count(rows: list[dict]) -> dict[str, dict[str, int]]:
	counts: dict[str, Counter] = {}
	for row in rows:
		counts.setdefault(row["place"], Counter())[row["word"]] += 1
	return {
		place: dict(sorted(words.items())) for place, words in sorted(counts.items())
	}


def _cut_batches(rows: list[dict], *, target: int) -> list[list[dict]]:
	# The files of one `@Concept` go to one `@Agent`, so a batch is cut only
	# between two folders.
	by_folder: dict[str, list[dict]] = {}
	for row in rows:
		by_folder.setdefault(row["path"].rsplit("/", 1)[0], []).append(row)
	batches: list[list[dict]] = []
	current: list[dict] = []
	for folder_rows in by_folder.values():
		if current and len(current) + len(folder_rows) > target * 1.25:
			batches.append(current)
			current = []
		current.extend(folder_rows)
		if len(current) >= target:
			batches.append(current)
			current = []
	if current:
		batches.append(current)
	return batches


def _batch_text(batch: list[dict]) -> str:
	lines: list[str] = []
	last = None
	for row in batch:
		if row["path"] != last:
			lines.append("")
			lines.append(f"===== {row['path']}")
			last = row["path"]
		lines.append(
			f"{row['line']:5} {row['place']:14} {row['bucket']:10} "
			f"{row['word']} | {row['text']}"
		)
	return "\n".join(lines).lstrip("\n") + "\n"


def review(
	name: str,
	*,
	places: list[str] | None = None,
	batch_target: int | None = None,
) -> dict:
	term = _resolve_term(name)
	has_system_term = any(
		term.name == known.name for known in system_term_py_module.load_system_terms()
	)
	rows = list_mentions(term)
	folder = (
		py_bootstrap.GROVE_FOLDER_ROOT
		/ _OUTPUT_FOLDER
		/ py_lib_py_module.url_name_from_concept(term.name)
	)
	folder.mkdir(parents=True, exist_ok=True)
	rows_path = folder / "rows.json"
	rows_path.write_text(
		json.dumps(rows, indent=1, ensure_ascii=False) + "\n", encoding="utf-8"
	)
	for stale in folder.glob("batch-*.txt"):
		stale.unlink()

	batches: list[dict] = []
	if batch_target is not None:
		chosen = [row for row in rows if not places or row["place"] in places]
		for number, batch in enumerate(
			_cut_batches(chosen, target=batch_target), start=1
		):
			batch_path = folder / f"batch-{number}.txt"
			batch_path.write_text(_batch_text(batch), encoding="utf-8")
			batches.append({
				"path": py_lib_py_module.grove_path(batch_path),
				"mentions": len(batch),
				"files": len({row["path"] for row in batch}),
			})

	return {
		"system_term": term.name,
		"written": has_system_term,
		"problems": list(term.problems),
		"mention_count": len(rows),
		"file_count": len({row["path"] for row in rows}),
		"by_bucket": dict(sorted(Counter(row["bucket"] for row in rows).items())),
		"counts": _count(rows),
		"rows_path": py_lib_py_module.grove_path(rows_path),
		"batches": batches,
	}


def survey(*, limit: int = 50) -> dict:
	system_probe_records = scan_system_probe_records(include_text=True)
	names = sorted({
		system_probe_record["mdai_file_title"]
		for system_probe_record in system_probe_records
		if system_probe_record.get("facet") == "spec" and system_probe_record.get("mdai_file_title")
	})
	single = {name.lower() for name in names if " " not in name}
	owners: dict[str, set[str]] = {}
	for name in names:
		parts = name.split(" ")
		if len(parts) < 2:
			continue
		for part in parts:
			word = part.lower().strip(",'")
			if len(word) > 2 and word not in _SHORT_FORM_STOP and word not in single:
				owners.setdefault(word, set()).add(name)

	def stand_in(word: str, *, name: str) -> system_term_py_module.SystemTerm:
		return system_term_py_module.SystemTerm(
			name=name,
			word=word,
			concepts=(),
			words=((word, system_term_py_module.UNRESOLVED),),
			problems=(),
		)

	terms = tuple(
		[stand_in(name.lower(), name=name) for name in names]
		+ [stand_in(word, name=f"short form: {word}") for word in sorted(owners)]
	)
	parts = {term: _WORD_RE.findall(term.word) for term in terms}
	settled = {
		word
		for term in system_term_py_module.load_system_terms(system_probe_records)
		for word, _bucket in term.words
	}

	lines: Counter = Counter()
	mdai_headings: Counter = Counter()
	files: dict[str, set[str]] = {}
	for path in py_lib_py_module.listed_files():
		rel = py_lib_py_module.grove_path(path)
		if (
			not rel.endswith(mdai_file_py_module.MDAI_SUFFIX)
			or rel.endswith(_PROBE_CACHE_SUFFIX)
			or py_lib_py_module.is_artifact_path(rel)
			or not path.is_file()
		):
			continue
		text = path.read_text(encoding="utf-8")
		# One pattern of every name is slow to run, so each file is held to
		# the names whose every word it writes.
		written = set(_WORD_RE.findall(text.lower()))
		for word in list(written):
			if word.endswith("ies"):
				written.add(word[:-3] + "y")
			if word.endswith("es"):
				written.add(word[:-2])
			if word.endswith("s"):
				written.add(word[:-1])
			if word.endswith("'s"):
				written.add(word[:-2])
		present = tuple(
			term for term in terms if all(part in written for part in parts[term])
		)
		seen: set[tuple[str, int]] = set()
		for mention in system_term_py_module.mdai_mentions(text, terms=present):
			if mention.place not in ("prose", "mdai heading"):
				continue
			key = (mention.term, mention.line)
			if key in seen:
				continue
			seen.add(key)
			lines[mention.term] += 1
			if mention.place == "mdai heading":
				mdai_headings[mention.term] += 1
			files.setdefault(mention.term, set()).add(rel)

	def entry(term_name: str) -> dict:
		return {
			"lines": lines[term_name],
			"mdai_heading_lines": mdai_headings[term_name],
			"files": len(files.get(term_name, ())),
		}

	full = sorted(
		(name for name in names if lines[name]), key=lambda name: (-lines[name], name)
	)
	short = sorted(
		(word for word in owners if lines[f"short form: {word}"]),
		key=lambda word: (-lines[f"short form: {word}"], word),
	)
	return {
		"names": [
			{"name": name, **entry(name), "settled": name.lower() in settled}
			for name in full[:limit]
		],
		"short_forms": [
			{
				"word": word,
				**entry(f"short form: {word}"),
				"settled": word in settled,
				"names": sorted(owners[word], key=len)[:4],
			}
			for word in short[:limit]
		],
	}

from pathlib import Path

import py_bootstrap
import py_lib_py_module
import mdai_file_py_module
import system_term_py_module


# `@Check for Forbidden Words Py Module Wrapper`


def _is_read(text: str, *, rel: str) -> bool:
	# `@Check for Forbidden Words - What Is Read`
	if py_lib_py_module.is_artifact_path(rel):
		return False
	try:
		document = mdai_file_py_module.MdaiFile.from_text(text)
	except Exception:
		# A file whose shape will not parse still holds its words, and
		# `@Mdai Linter` reports the shape.
		return True
	return not (document.no_lint or document.no_lint_concept_reference)


def _text_findings(
	text: str,
	*,
	rel: str,
	terms: tuple[system_term_py_module.SystemTerm, ...],
) -> list[dict]:
	return [
		{
			"path": rel,
			"line": mention.line,
			"word": mention.word,
			"system_term": mention.term,
			"message": (
				f'"{mention.word}" stands bare, and `@{mention.term}` forbids it: '
				"write the `@Concept Reference` it means, or another word"
			),
		}
		for mention in system_term_py_module.forbidden_mentions(text, terms=terms)
	]


def _read_texts(paths: list[str]) -> list[tuple[str, str]]:
	texts: list[tuple[str, str]] = []
	for path in paths:
		absolute = Path(path)
		if not absolute.is_absolute():
			absolute = py_bootstrap.GROVE_FOLDER_ROOT / absolute
		if absolute.suffix != mdai_file_py_module.MDAI_SUFFIX or not absolute.is_file():
			continue
		try:
			text = absolute.read_text(encoding="utf-8")
		except (UnicodeDecodeError, OSError):
			continue
		rel = py_lib_py_module.grove_path(absolute)
		if _is_read(text, rel=rel):
			texts.append((rel, text))
	return texts


def check_for_forbidden_words(paths: list[str]) -> list[dict]:
	texts = _read_texts(paths)
	# A change with no `@Mdai File` to read never pays for the walk that finds each `@System Term`.
	if not texts:
		return []
	terms = system_term_py_module.load_system_terms()
	findings: list[dict] = []
	for rel, text in texts:
		findings.extend(_text_findings(text, rel=rel, terms=terms))
	return findings

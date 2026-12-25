from pathlib import Path

import py_bootstrap
import py_lib_py_module
import mdai_file_py_module
import system_probe_py_module
import system_term_py_module
import version_control_py_module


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


def check_for_forbidden_words(paths: list[str], *, commit: str | None = None) -> list[dict]:
	shared = [
		py_lib_py_module.grove_path(py_bootstrap.GROVE_FOLDER_ROOT / path)
		for path in paths if Path(path).suffix == mdai_file_py_module.MDAI_SUFFIX
	]
	shared = [path for path in shared if not py_lib_py_module.is_artifact_path(path)]
	if not shared:
		return []
	# The writeset can be newer than the running code and older than HEAD.
	files = version_control_py_module.files_at(commit=commit or py_lib_py_module.CommittedFiles().commit)
	texts = []
	for rel in shared:
		if rel in files:
			text = files[rel].decode("utf-8")
			if _is_read(text, rel=rel):
				texts.append((rel, text))
	if not texts:
		return []
	records = system_probe_py_module.scan_system_probe_records(files=files, artifacts={}, include_text=True)
	terms = system_term_py_module.load_system_terms(records)
	return [finding for rel, text in texts for finding in _text_findings(text, rel=rel, terms=terms)]

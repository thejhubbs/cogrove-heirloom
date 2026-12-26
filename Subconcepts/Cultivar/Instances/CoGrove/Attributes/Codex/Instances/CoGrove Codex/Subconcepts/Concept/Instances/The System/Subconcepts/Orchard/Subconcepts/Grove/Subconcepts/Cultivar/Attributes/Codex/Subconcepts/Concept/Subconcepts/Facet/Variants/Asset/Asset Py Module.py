from pathlib import PurePosixPath

import py_bootstrap  # noqa: F401

import mdai_file_py_module


# `@Asset - Assets Table Section`: the `@Mdai Heading` of the section, and
# the cell of each row under it that gives one path, in backticks, from the
# `@Concept - Folder` of the `@Promise Facet` that holds the section, or from the
# `@Grove` `@Folder - Root` where it begins with `/` (`@Asset - Assets Table Section - Root Path`).
ASSETS_TABLE = "Assets Table"
ROOT_PREFIX = "/"
_SECTION_LINE = f"## {ASSETS_TABLE}"
_PATH_COLUMN = "Path"
_PATH_LINE = f"#### {_PATH_COLUMN}"
_FENCE = "```"


# The path a `Path` cell gives: its one line, between backticks.
def _path_of(cell: str | None) -> str | None:
	text = (cell or "").strip()
	if len(text) < 3 or "\n" in text or not (text.startswith("`") and text.endswith("`")):
		return None
	path = text[1:-1]
	return path if path and "`" not in path else None


def parse_assets_table(promise_facet_text: str) -> list[str]:
	document = mdai_file_py_module.MdaiFile.from_text(promise_facet_text)
	mdai_table = document.mdai_table(ASSETS_TABLE, required=False)
	if mdai_table is None:
		return []
	paths: list[str] = []
	for row in mdai_table.rows:
		column = row.column(_PATH_COLUMN)
		path = _path_of(column.value if column is not None else None)
		if path is None:
			raise ValueError(
				f"the row {row.id!r} of `{_SECTION_LINE}` gives no `{_PATH_COLUMN}`: "
				f"one path in backticks, under `{_PATH_LINE}`"
			)
		paths.append(path)
	return paths


def grove_path_of(path: str, *, promise_facet_path: str) -> str:
	if path.startswith(ROOT_PREFIX):
		return path[len(ROOT_PREFIX):]
	return f"{PurePosixPath(promise_facet_path).parent.as_posix()}/{path}"


def _relative(path: str, *, folder: str) -> str | None:
	prefix = f"{folder}/"
	return path[len(prefix):] if path.startswith(prefix) else None


def follow_moves(
	promise_facet_text: str,
	*,
	promise_facet_path: str,
	new_promise_facet_path: str,
	moves: dict[str, str],
) -> tuple[str, int]:
	# A row of the folder gives a path from the folder its `@Promise Facet` sits in,
	# so it follows a file only where the file stays inside that folder: a
	# folder that moves whole changes no row, and a file that leaves it has no
	# row to follow to. A root row gives a path from the `@Grove`
	# `@Folder - Root`, so it follows its file wherever the file goes, and no
	# move of the folder changes it. The name of a row is its own, and no move
	# changes it.
	if _SECTION_LINE not in promise_facet_text:
		return promise_facet_text, 0
	folder = PurePosixPath(promise_facet_path).parent.as_posix()
	new_folder = PurePosixPath(new_promise_facet_path).parent.as_posix()
	renamed_rows: dict[str, str] = {}
	for old, new in moves.items():
		if old != new:
			renamed_rows[f"{ROOT_PREFIX}{old}"] = f"{ROOT_PREFIX}{new}"
		old_row = _relative(old, folder=folder)
		new_row = _relative(new, folder=new_folder)
		if old_row is not None and new_row is not None and old_row != new_row:
			renamed_rows[old_row] = new_row
	if not renamed_rows:
		return promise_facet_text, 0

	lines = promise_facet_text.split("\n")
	in_section = False
	in_fence = False
	in_path = False
	count = 0
	for index, line in enumerate(lines):
		if line.startswith(_FENCE):
			in_fence = not in_fence
			continue
		if in_fence:
			continue
		if line.startswith("## ") or line == "---":
			in_section = line == _SECTION_LINE
			in_path = False
			continue
		if not in_section:
			continue
		if line.startswith("#"):
			in_path = line == _PATH_LINE
			continue
		if in_path and line.strip():
			in_path = False
			path = _path_of(line)
			if path in renamed_rows:
				lines[index] = f"`{renamed_rows[path]}`"
				count += 1
	return "\n".join(lines), count

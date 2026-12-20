from pathlib import Path
from typing import Iterator

import py_bootstrap

import py_lib_py_module


KEY_STRATEGIES = ("stem", "name", "path")


def _passes_filters(
	candidate: Path,
	*,
	allowed_files: set[Path],
	ext_filter: str | None,
) -> bool:
	if candidate.resolve() not in allowed_files:
		return False
	if ext_filter is not None and candidate.suffix != ext_filter:
		return False
	return True


def _walk_input(
	input_path: Path,
	*,
	deep: bool,
	allowed_files: set[Path],
	ext_filter: str | None,
) -> Iterator[Path]:
	if input_path.is_file():
		if _passes_filters(input_path, allowed_files=allowed_files, ext_filter=ext_filter):
			yield input_path
		return

	if not input_path.is_dir():
		return

	if deep:
		candidates = sorted(p for p in input_path.rglob("*") if p.is_file())
	else:
		candidates = sorted(p for p in input_path.iterdir() if p.is_file())

	for candidate in candidates:
		if _passes_filters(candidate, allowed_files=allowed_files, ext_filter=ext_filter):
			yield candidate


def _key_for(path: Path, *, strategy: str) -> str:
	if strategy == "stem":
		return path.stem
	if strategy == "name":
		return path.name
	if strategy == "path":
		return py_lib_py_module.grove_path(path)
	raise ValueError(f"unknown key strategy: {strategy}")


def _resolve_input_depth(input_str: str, *, default_deep: bool) -> tuple[str, bool]:
	if input_str.endswith("#shallow"):
		return input_str[:-8], False
	if input_str.endswith("#deep"):
		return input_str[:-5], True
	return input_str, default_deep


def assemble(
	*,
	inputs: list[str],
	allowed_files: set[Path],
	strategy: str,
	ext_filter: str | None,
	default_deep: bool,
) -> dict:
	if strategy not in KEY_STRATEGIES:
		raise ValueError(
			f"unknown key strategy: {strategy!r}; "
			f"expected one of {', '.join(KEY_STRATEGIES)}"
		)
	files: dict[str, str] = {}
	seen_paths: dict[str, Path] = {}
	skipped: list[str] = []

	for input_str in inputs:
		path_str, deep = _resolve_input_depth(input_str, default_deep=default_deep)
		input_path = (py_bootstrap.GROVE_FOLDER_ROOT / path_str).resolve()
		if not input_path.exists():
			raise ValueError(f"input not found: {path_str}")

		for file_path in _walk_input(input_path, deep=deep, allowed_files=allowed_files, ext_filter=ext_filter):
			rel = py_lib_py_module.grove_path(file_path)
			try:
				contents = file_path.read_text(encoding="utf-8")
			except UnicodeDecodeError:
				skipped.append(rel)
				continue
			except OSError as exc:
				raise ValueError(f"failed to read {rel}: {exc}") from exc
			key = _key_for(file_path, strategy=strategy)
			if key in files:
				other = py_lib_py_module.grove_path(seen_paths[key])
				raise ValueError(f"key collision: {key!r} from {other} and {rel}")
			files[key] = contents
			seen_paths[key] = file_path

	result: dict = {
		"input_count": len(inputs),
		"file_count": len(files),
		"files": files,
	}
	if skipped:
		result["skipped"] = skipped
	return result

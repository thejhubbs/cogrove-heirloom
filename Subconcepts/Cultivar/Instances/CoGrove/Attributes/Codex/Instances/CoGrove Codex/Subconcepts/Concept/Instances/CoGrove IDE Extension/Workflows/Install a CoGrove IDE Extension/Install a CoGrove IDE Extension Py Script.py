import json
import shutil
import subprocess
import sys
from pathlib import Path

import py_bootstrap
import ide_py_module
import install_dependencies_py_module
import py_lib_py_module
import sync_probe_caches_py_module
from py_lib_py_module import emit_error, emit_json, grove_path, run_main
from py_script_wrapper_py_module import pycli_parser

_EXTENSION = py_bootstrap.code_path(__file__).parents[2]
_EXTENSION_DIR = py_bootstrap.CODE_FOLDER / _EXTENSION
_VSIX = py_bootstrap.GROVE_FOLDER_ROOT / _EXTENSION / "dist/cogrove-ide.vsix"
# The id this extension was installed under while it was `Mdai IDE Extension`, so that
# no editor keeps both copies.
_OLD_EXTENSION_ID = "local.mdai-ide"
_VSCE_FLAGS = ["--no-dependencies", "--allow-missing-repository", "--skip-license"]


def _extension_id() -> str:
	pkg = json.loads((_EXTENSION_DIR / "package.json").read_text(encoding="utf-8"))
	return f"{pkg['publisher']}.{pkg['name']}"


def _require(command: str, *, path: str | None = None, hint: str = "") -> str:
	found = shutil.which(command, path=path)
	if found is None:
		raise RuntimeError(f"`{command}` not found{hint}")
	return found


def _resolved(line: list[str]) -> list[str]:
	return [_require(line[0], hint=" on PATH"), *line[1:]]


def _installed() -> set[str]:
	result = subprocess.run(
		_resolved(ide_py_module.list_extensions_line()), capture_output=True, text=True, stdin=subprocess.DEVNULL
	)
	if result.returncode != 0:
		raise RuntimeError(f"listing the extensions of the editor exited {result.returncode}")
	return {line.strip() for line in result.stdout.splitlines() if line.strip()}


def _run(args: list[str]) -> None:
	result = subprocess.run(args, cwd=str(_EXTENSION_DIR), stdout=sys.stderr, stderr=subprocess.STDOUT)
	if result.returncode != 0:
		raise RuntimeError(f"`{Path(args[0]).stem} {args[1]}` exited {result.returncode}")


def main(argv: list[str] | None = None) -> int:
	args = pycli_parser(file=__file__, argv=argv)
	extension_id = _extension_id()

	try:
		editor = ide_py_module.cli()
		if args.uninstall:
			_run(_resolved(ide_py_module.uninstall_extension_line(extension_id)))
			emit_json({"status": "uninstalled", "editor": editor, "extension_id": extension_id})
			return 0
		install = _resolved(ide_py_module.install_extension_line(_VSIX))
		with install_dependencies_py_module.using_packages(py_bootstrap.GROVE_FOLDER_ROOT, packages="npm"):
			vsce = _require(
				"vsce",
				path=str(py_bootstrap.GROVE_FOLDER_ROOT / "node_modules/.bin"),
				hint="; run `pycli install_dependencies_py_script`",
			)
			sync_probe_caches_py_module.write_tsconfig_paths(
				py_bootstrap.CODE_FOLDER, paths=py_lib_py_module.CommittedFiles().paths,
			)
			_VSIX.parent.mkdir(parents=True, exist_ok=True)
			_run([vsce, "package", *_VSCE_FLAGS, "--out", str(_VSIX)])
		removed = sorted({_OLD_EXTENSION_ID} & _installed())
		for old in removed:
			_run(_resolved(ide_py_module.uninstall_extension_line(old)))
		_run(install)
	except (OSError, RuntimeError) as exc:
		emit_error(str(exc))
		return 1

	emit_json({
		"status": "installed",
		"editor": editor,
		"extension_id": extension_id,
		"vsix": grove_path(_VSIX),
		"removed": removed,
	})
	return 0


if __name__ == "__main__":
	sys.exit(run_main(main))

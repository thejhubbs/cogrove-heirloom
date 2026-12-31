import json
import shutil
import subprocess
import sys

import py_bootstrap
import ide_extension_management_py_module
import ide_py_module
import install_dependencies_py_module
import py_lib_py_module
import ts_module_py_module
import ts_py_module
from py_lib_py_module import emit_error, emit_json, grove_path, run_main
from py_script_wrapper_py_module import pycli_parser

_EXTENSION = py_bootstrap.code_path(__file__).parents[2]
_EXTENSION_DIR = py_bootstrap.CODE_FOLDER / _EXTENSION
_VSIX = py_bootstrap.GROVE_FOLDER_ROOT / _EXTENSION / "dist/cogrove-ide.vsix"
_VSCE_FLAGS = ["--no-dependencies", "--allow-missing-repository", "--skip-license"]


def _extension_id() -> str:
	pkg = json.loads((_EXTENSION_DIR / "package.json").read_text(encoding="utf-8"))
	return f"{pkg['publisher']}.{pkg['name']}"


@install_dependencies_py_module.using_packages(packages=ts_py_module.PACKAGES)
def _pack() -> None:
	vsce = shutil.which("vsce", path=str(py_bootstrap.GROVE_FOLDER_ROOT / "node_modules/.bin"))
	if vsce is None:
		raise RuntimeError("`vsce` not found; run `pycli install_dependencies_py_script`")
	ts_module_py_module.write_tsconfig_paths(
		py_bootstrap.CODE_FOLDER, paths=py_lib_py_module.CommittedFiles().paths,
	)
	_VSIX.parent.mkdir(parents=True, exist_ok=True)
	result = subprocess.run(
		[vsce, "package", *_VSCE_FLAGS, "--out", str(_VSIX)],
		cwd=_EXTENSION_DIR, stdout=sys.stderr, stderr=subprocess.STDOUT,
	)
	if result.returncode:
		raise RuntimeError(f"`vsce package` exited {result.returncode}")


def main(argv: list[str] | None = None) -> int:
	args = pycli_parser(file=__file__, argv=argv)
	extension_id = _extension_id()

	try:
		editor = ide_py_module.cli()
		if args.uninstall:
			ide_extension_management_py_module.uninstall(extension_id)
			emit_json({"status": "uninstalled", "editor": editor, "extension_id": extension_id})
			return 0
		# An editor out of reach is said before the long build.
		ide_extension_management_py_module.installed()
		_pack()
		ide_extension_management_py_module.install(extension_id, package=_VSIX)
	except (OSError, RuntimeError) as exc:
		emit_error(str(exc))
		return 1

	emit_json({"status": "installed", "editor": editor, "extension_id": extension_id, "vsix": grove_path(_VSIX)})
	return 0


if __name__ == "__main__":
	sys.exit(run_main(main))

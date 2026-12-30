import sys
import venv
from pathlib import Path
from types import SimpleNamespace

import pytest

import py_bootstrap
import py_lib_py_module
import py_py_module
import version_control_py_module
import version_control_repository_py_module


pytestmark = pytest.mark.usefixtures("dependency_sections")


def test_missing_modules_are_named_by_the_python_asked() -> None:
	assert py_py_module._missing_modules(Path(sys.executable), names=("json", "no_such_module_here")) == [
		"no_such_module_here"
	]


def test_python_venv_names_the_part_missing(tmp_path: Path, monkeypatch) -> None:
	monkeypatch.setattr(py_py_module, "_missing_modules", lambda python, *, names: [])
	assert py_py_module._check_python_venv(tmp_path)[0] == "ok"
	monkeypatch.setattr(py_py_module, "_missing_modules", lambda python, *, names: ["ensurepip"])
	result = py_py_module._check_python_venv(tmp_path)
	assert result[0] == "warn"
	assert "lacks venv;" in result[1]


def test_python_venv_asks_the_python_outside_the_venv(tmp_path: Path, monkeypatch) -> None:
	assert py_py_module._machine_python(tmp_path) == Path(sys.executable)
	outside = tmp_path / "base/python3"
	outside.parent.mkdir()
	outside.write_text("", encoding="utf-8")
	(tmp_path / ".venv").mkdir()
	(tmp_path / ".venv/pyvenv.cfg").write_text(f"executable = {outside}\n", encoding="utf-8")
	assert py_py_module._machine_python(tmp_path) == outside


def test_a_missing_environment_names_the_committed_version(tmp_path: Path) -> None:
	_package(tmp_path, file="Web", name="uvicorn", version=">=0.54,<1")
	lock = tmp_path / "requirements.lock"
	lock.write_text("# declared: uvicorn>=0.54,<1\nuvicorn==0.58.0\n")
	version_control_repository_py_module.start_repository("dev", root=tmp_path)
	version_control_py_module.commit_paths([lock.name], message="Keep the version", root=tmp_path)
	lock.unlink()
	result = _check_venv(tmp_path)
	assert result[0] == "fail"
	assert "install_dependencies_py_script" in result[1]
	assert "uvicorn==0.58.0 (Web.mdai)" in result[1]


def test_venv_warns_when_the_local_launcher_needs_installing(tmp_path: Path, monkeypatch) -> None:
	monkeypatch.setattr(py_py_module, "venv_python", lambda root: root)
	monkeypatch.setattr(py_py_module, "venv_usable", lambda root: True)
	monkeypatch.setattr(py_py_module, "_pip_problem", lambda root, **kwargs: None)
	monkeypatch.setattr(py_py_module, "_distribution_versions", lambda python: {})
	(tmp_path / "Subconcepts/Cultivar/Instances").mkdir(parents=True)
	(tmp_path / "requirements.lock").write_text("# declared:\n", encoding="utf-8")
	local = _install_venv_launcher(tmp_path)
	working = tmp_path / "pycli_launcher.py"
	working.write_text("# draft\n", encoding="utf-8")
	assert _check_venv(tmp_path)[0] == "ok"
	local.write_bytes(working.read_bytes())
	stale = _check_venv(tmp_path)
	assert stale[0] == "warn" and "differs" in stale[1]
	local.unlink()
	missing = _check_venv(tmp_path)
	assert missing[0] == "warn" and str(local) in missing[1]
	assert "install_dependencies_py_script" in missing[1]


def test_venv_follows_the_committed_lock_even_with_a_saved_correction(tmp_path: Path, monkeypatch) -> None:
	monkeypatch.setattr(py_py_module, "venv_python", lambda root: root)
	monkeypatch.setattr(py_py_module, "venv_usable", lambda root: True)
	monkeypatch.setattr(py_py_module, "_pip_problem", lambda root, **kwargs: None)
	monkeypatch.setattr(py_py_module, "_distribution_versions", lambda python: {})
	(tmp_path / "Subconcepts/Cultivar/Instances").mkdir(parents=True)
	_install_venv_launcher(tmp_path)
	lock = tmp_path / "requirements.lock"
	lock.write_text("# declared: pytest\n", encoding="utf-8")
	assert "requirements.lock, which is missing" in _check_venv(tmp_path)[1]
	version_control_py_module.commit_paths([lock.name], message="Declare pytest", root=tmp_path)
	lock.write_text("# declared:\n", encoding="utf-8")
	broken = _check_venv(tmp_path)
	assert broken[0] == "fail" and "--resolve python" in broken[1]
	version_control_py_module.commit_paths([lock.name], message="Remove pytest", root=tmp_path)
	lock.unlink()
	assert _check_venv(tmp_path)[0] == "ok"


def test_a_lock_alone_cannot_supply_a_missing_or_incompatible_distribution(tmp_path: Path, monkeypatch) -> None:
	for file in ("Alpha", "Beta"):
		_package(tmp_path, file=file, name="croniter", version=">=6,<7")
	(tmp_path / "requirements.lock").write_text("# declared: croniter>=6,<7\ncroniter==6.2.4\n")
	monkeypatch.setattr(py_py_module, "venv_python", lambda root: root)
	monkeypatch.setattr(py_py_module, "venv_usable", lambda root: True)
	monkeypatch.setattr(py_py_module, "_pip_problem", lambda root, **kwargs: None)
	_install_venv_launcher(tmp_path)
	held = {}
	monkeypatch.setattr(py_py_module, "_distribution_versions", lambda python: held)
	for versions in ({}, {"croniter": "5.0.0"}):
		held.update(versions)
		result = _check_venv(tmp_path)
		assert result[0] == "fail"
		for part in ("croniter", "Alpha.mdai", "Beta.mdai", "install_dependencies_py_script"):
			assert part in result[1]
	held["croniter"] = "6.2.4"
	assert _check_venv(tmp_path)[0] == "ok"


def test_an_indirect_pin_must_be_present_in_both_places(tmp_path: Path, monkeypatch) -> None:
	_package(tmp_path, file="Web", name="uvicorn", version=">=0.54,<1")
	lock = tmp_path / "requirements.lock"
	direct = "# declared: uvicorn>=0.54,<1\nuvicorn==0.54.0\n"
	lock.write_text(direct + "Click==8.5.1\n")
	_install_venv_launcher(tmp_path)
	installed = {"uvicorn": "0.54.0", "click": "8.5.0", "pip": "25.1"}
	monkeypatch.setattr(py_py_module, "venv_python", lambda root: root)
	monkeypatch.setattr(py_py_module, "venv_usable", lambda root: True)
	monkeypatch.setattr(py_py_module, "_distribution_versions", lambda python: installed)
	lock.write_text(direct + "click==8.5.0\n")
	check = _check_venv
	assert "click installed at 8.5.0, locked at 8.5.1" in check(tmp_path)[1]
	del installed["click"]
	assert "click missing from .venv, locked at 8.5.1" in check(tmp_path)[1]
	installed["click"] = "8.5.1"
	lock.write_text(direct)
	version_control_py_module.commit_paths([lock.name], message="Omit Click", root=tmp_path)
	assert "click installed at 8.5.1, missing from requirements.lock" in check(tmp_path)[1]


def test_pip_finds_a_requirement_missing_from_both_the_lock_and_the_environment(tmp_path: Path, monkeypatch) -> None:
	# Only distribution metadata is needed. This installation fetches no packages.
	monkeypatch.setenv("PIP_NO_INDEX", "1")
	_package(tmp_path, file="Web", name="server", version=">=1,<2")
	lock = tmp_path / "requirements.lock"
	lock.write_text("# declared: server>=1,<2\nserver==1.5\n")
	_install_venv_launcher(tmp_path)
	venv.EnvBuilder(with_pip=True, symlinks=True).create(tmp_path / ".venv")
	site = next((tmp_path / ".venv/lib").glob("python*/site-packages"))
	metadata = site / "server-1.5.dist-info"
	metadata.mkdir()
	(metadata / "METADATA").write_text("Metadata-Version: 2.1\nName: server\nVersion: 1.5\nRequires-Dist: helper\n")
	result = _check_venv(tmp_path)
	assert result[0] == "fail" and "helper" in result[1]
	(metadata / "METADATA").write_text("Metadata-Version: 2.1\nName: server\nVersion: 1.5\n")
	assert _check_venv(tmp_path)[0] == "ok"


def test_the_probe_asks_the_target_environment_for_distribution_names() -> None:
	versions = py_py_module._distribution_versions(Path(sys.executable))
	assert versions["pytest"] == pytest.__version__


def test_the_install_command_offers_the_override_only_on_a_managed_python(tmp_path: Path, monkeypatch) -> None:
	monkeypatch.setattr(py_py_module.sysconfig, "get_path", lambda name: str(tmp_path))
	command = py_py_module._pip_install()
	assert command.endswith(" --install-launcher")
	assert "pip install --user ." not in command
	(tmp_path / "EXTERNALLY-MANAGED").write_text("", encoding="utf-8")
	assert py_py_module._pip_install() == command + " --break-system-packages"


def test_launcher_flags_an_editable_leftover(tmp_path: Path, monkeypatch) -> None:
	site_packages = tmp_path / "site-packages"
	site_packages.mkdir()
	(site_packages / "__editable__.py_cli-0.1.0.pth").write_text("", encoding="utf-8")
	monkeypatch.setattr(py_py_module, "_site_packages_folders", lambda: [site_packages])
	monkeypatch.setattr(py_py_module.shutil, "which", lambda name: "pycli")
	result = py_py_module._check_launcher(SimpleNamespace(root=tmp_path))
	assert result[0] == "fail"
	assert "editable" in result[1]


def test_launcher_compares_the_installed_copy_to_the_commit_of_this_call(test_grove: Path, tmp_path: Path, monkeypatch) -> None:
	site_packages = tmp_path / "site-packages"
	site_packages.mkdir()
	working = test_grove / "pycli_launcher.py"
	installed = site_packages / working.name
	original = working.read_bytes()
	installed.write_bytes(original.replace(b"\n", b"\r\n"))
	monkeypatch.setattr(py_py_module, "_site_packages_folders", lambda: [site_packages])
	monkeypatch.setattr(py_py_module.shutil, "which", lambda name: None)
	missing = py_py_module._check_launcher(py_lib_py_module.CommittedFiles())
	assert missing[0] == "fail"
	install = py_py_module._pip_install()
	assert install in missing[1]
	monkeypatch.setattr(py_py_module.shutil, "which", lambda name: "pycli")
	working.write_text("draft", encoding="utf-8")
	assert py_py_module._check_launcher(py_lib_py_module.CommittedFiles())[0] == "ok"
	first = version_control_py_module.current_commit()
	version_control_py_module.commit_paths([working.name], message="Change the launcher")
	working.unlink()
	with monkeypatch.context() as patch:
		patch.setattr(py_bootstrap, "CALL_COMMIT", first)
		assert py_py_module._check_launcher(py_lib_py_module.CommittedFiles())[0] == "ok"
	changed = py_py_module._check_launcher(py_lib_py_module.CommittedFiles())
	assert changed[0] == "warn"
	assert "differs" in changed[1] and install in changed[1]
	installed.write_text("draft", encoding="utf-8")
	assert py_py_module._check_launcher(py_lib_py_module.CommittedFiles())[0] == "ok"
	installed.unlink()
	unknown = py_py_module._check_launcher(py_lib_py_module.CommittedFiles())
	assert unknown[0] == "warn" and install in unknown[1]


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

def _check_venv(root: Path) -> tuple[str, str]:
	declarations = py_py_module.declared_packages(root)
	return py_py_module._check_venv(py_lib_py_module.CommittedFiles(root=root), declarations=declarations)


def _install_venv_launcher(root: Path) -> Path:
	version_control_repository_py_module.start_repository("dev", root=root)
	launcher = root / "pycli_launcher.py"
	launcher.write_text("# Grove Python launcher 1\n", encoding="utf-8")
	names = [launcher.name]
	if (root / "requirements.lock").is_file():
		names.append("requirements.lock")
	version_control_py_module.commit_paths(names, message="Record the launcher", root=root)
	local = root / ".venv/bin/pycli_launcher.py"
	local.parent.mkdir(parents=True)
	local.write_bytes(launcher.read_bytes())
	return local


def _package(root: Path, *, file: str, name: str, version: str) -> None:
	(root / f"{file}.mdai").write_text(
		f"# {file}\n\n---\n\n## Introduces Py Dependencies\n\n### Python Packages\n\n#### {name}\n\n{version}\n"
	)

import json
from pathlib import Path
import subprocess

import pytest

import py_bootstrap
import orchard_py_module
import prepare_an_agent_py_module
import set_up_an_orchard_py_module
import set_up_an_orchard_py_script
import version_control_py_module
import version_control_repository_py_module


def _git(*args: str, root: Path) -> str:
	return subprocess.run(["git", "-C", str(root), *args], capture_output=True, check=True, text=True).stdout.strip()


def _clone(root: Path, *, branch: str = "main") -> Path:
	root.mkdir(parents=True)
	version_control_repository_py_module.start_repository(branch, root=root)
	for name in orchard_py_module.GROVE_MARKERS:
		(root / name).touch()
	version_control_py_module.commit_paths(list(orchard_py_module.GROVE_MARKERS), root=root, message="Source")
	return root


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
	for role in ("AUTHOR", "COMMITTER"):
		monkeypatch.setenv(f"GIT_{role}_NAME", "Test")
		monkeypatch.setenv(f"GIT_{role}_EMAIL", "test@example.org")
	return tmp_path.resolve() / "Robin's Workshop"


@pytest.mark.parametrize("channel", ["main", "staging"])
def test_only_the_home_is_created(home: Path, channel: str, monkeypatch: pytest.MonkeyPatch, capsys) -> None:
	root = _clone(orchard_py_module.heirloom_folder(home), branch=channel)
	head = _git("rev-parse", "HEAD", root=root)
	assert orchard_py_module.orchard_of(root) is None
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", root)
	assert set_up_an_orchard_py_script.main(["--purpose", "Try recipes together."]) == 0
	result = json.loads(capsys.readouterr().out)
	assert result == {"orchard": str(home), "commit": _git("rev-parse", "HEAD", root=home), "created": True}
	assert _git("remote", root=home) == ""
	for filename in ("README.md", "AGENTS.md"):
		assert "Attributes/Heirloom%20Grove/README.md#plant-one" in (home / filename).read_text(encoding="utf-8")
	assert _git("rev-parse", "HEAD", root=root) == head
	assert _git("status", "--porcelain", root=root) == ""
	assert _git("branch", "--show-current", root=root) == channel
	assert orchard_py_module.orchard_groves(home) == [root]
	assert set(version_control_py_module.tracked_paths(root=home)) == {
		".gitignore", "AGENTS.md", "README.md", "Robin's Workshop.mdai", "Robin's Workshop Charter.mdai",
		"Subconcepts/Grove/Instances/.gitkeep",
	}
	other = _clone(orchard_py_module.groves_folder(home) / "Heirloom Grove")
	for copy, role in ((root, "heirloom_grove"), (other, "inside_groves")):
		monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", copy)
		payload = {"files": {}}
		warnings = []
		prepare_an_agent_py_module._bundle_orchard(payload, warnings=warnings)
		assert warnings == []
		assert payload["orchard"]["place"] == role
		assert payload["files"]["Robin's Workshop"].startswith("# Robin's Workshop\n")
		assert payload["files"]["Robin's Workshop Charter"].endswith("## Framing\n\nTry recipes together.\n")
	(home / ".env").write_text("private", encoding="utf-8")
	assert _git("status", "--porcelain", root=home) == ""
	assert set_up_an_orchard_py_module.start(root=root, purpose="Try recipes together.") == {**result, "created": False}


def test_without_a_charter_and_after_a_failed_first_commit(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	root = _clone(orchard_py_module.heirloom_folder(home))
	with monkeypatch.context() as patch:
		patch.setenv("GIT_AUTHOR_NAME", "")
		with pytest.raises(RuntimeError):
			set_up_an_orchard_py_module.start(root=root)
	assert list(home.iterdir()) == [root.parent]
	set_up_an_orchard_py_module.start(root=root)
	assert not orchard_py_module.charter_path(home).exists()
	assert _git("rev-list", "--count", "HEAD", root=home) == "1"
	assert not set_up_an_orchard_py_module.start(root=root)["created"]
	with pytest.raises(ValueError):
		set_up_an_orchard_py_module.start(root=root, purpose="Change the plans.")
	assert not orchard_py_module.charter_path(home).exists()


def test_a_retry_keeps_the_part_already_written(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	root = _clone(orchard_py_module.heirloom_folder(home))
	open_path = Path.open

	def interrupted(path: Path, *args, **kwargs):
		if path == home / "AGENTS.md":
			raise OSError("interrupted")
		return open_path(path, *args, **kwargs)

	with monkeypatch.context() as changes:
		changes.setattr(Path, "open", interrupted)
		with pytest.raises(OSError, match="interrupted"):
			set_up_an_orchard_py_module.start(root=root)
	assert not (home / ".git").exists()
	ignore = home / ".gitignore"
	before = ignore.stat()
	assert set_up_an_orchard_py_module.start(root=root)["created"]
	assert ignore.stat().st_ino == before.st_ino and ignore.stat().st_mtime_ns == before.st_mtime_ns
	assert _git("status", "--porcelain", root=home) == ""
	assert _git("rev-list", "--count", "HEAD", root=home) == "1"


@pytest.mark.parametrize("name", ["Heirloom Grove", "One  Two", "My_Desk", "Empty "])
def test_an_unsuitable_name_leaves_the_home_untouched(home: Path, name: str) -> None:
	home = home.with_name(name)
	root = _clone(orchard_py_module.heirloom_folder(home))
	with pytest.raises(ValueError, match="own name"):
		set_up_an_orchard_py_module.start(root=root)
	assert list(home.iterdir()) == [root.parent]


@pytest.mark.parametrize("kind", ["working", "standalone", "dev"])
def test_only_a_serving_clone_can_start_a_home(home: Path, kind: str) -> None:
	root = _clone({
		"standalone": home / "Heirloom Grove",
		"working": orchard_py_module.groves_folder(home) / "Heirloom Grove",
		"dev": orchard_py_module.heirloom_folder(home),
	}[kind], branch="dev" if kind == "dev" else "main")
	with pytest.raises(ValueError, match="serving clone"):
		set_up_an_orchard_py_module.start(root=root)
	assert not (home / ".git").exists()


@pytest.mark.parametrize("kind", ["occupied", "linked", "nested", "draft", "purpose", "existing"])
def test_refusal_keeps_existing_work(home: Path, kind: str, monkeypatch: pytest.MonkeyPatch, capsys) -> None:
	root = _clone(orchard_py_module.heirloom_folder(home))
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", root)
	if kind == "occupied":
		(home / "other").touch()
	if kind == "linked":
		(home / "Subconcepts").symlink_to(home.parent, target_is_directory=True)
	if kind == "nested":
		version_control_repository_py_module.start_repository("main", root=home.parent)
	if kind == "draft":
		(home / "README.md").write_text("Draft", encoding="utf-8")
	if kind == "existing":
		set_up_an_orchard_py_module.start(root=root)
		_git("remote", "add", "origin", "https://example.org/owner/repo", root=home)
		(home / "README.md").write_text("Draft", encoding="utf-8")
	before = {p: p.read_bytes() for p in home.rglob("*") if p.is_file()}
	assert set_up_an_orchard_py_script.main(["--purpose", "More\nlines"] if kind == "purpose" else []) == 1
	assert json.loads(capsys.readouterr().out)["error"]
	assert before == {p: p.read_bytes() for p in home.rglob("*") if p.is_file()}
	assert not (home.parent / "Grove").exists()

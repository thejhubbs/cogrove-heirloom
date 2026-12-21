import subprocess
import sys
from pathlib import Path

import pytest

import py_bootstrap
import bring_staging_in_py_module
import grove_version_control_py_module
import version_control_merge_py_module
import version_control_py_module


_INDEX = "index.txt"
# Taken before any test points GROVE_FOLDER_ROOT at its throwaway `@Grove`.
_REAL_ROOT = py_bootstrap.GROVE_FOLDER_ROOT


def _git(*args: str, root: Path) -> str:
	return subprocess.run(
		["git", "-C", str(root), *args],
		check=True,
		capture_output=True,
		text=True,
	).stdout


def _head(root: Path, *, ref: str = "HEAD") -> str:
	return _git("rev-parse", ref, root=root).strip()


def _write(root: Path, *, rel: str, text: str) -> Path:
	path = root / rel
	path.parent.mkdir(parents=True, exist_ok=True)
	path.write_text(text, encoding="utf-8")
	return path


def _render_index(root: Path) -> str:
	# The stand-in generator: one line for each file of a `@Concept`, so two folders
	# that each add a `@Concept` conflict in it, as the probe caches do.
	concepts = sorted(p.name for p in (root / "concepts").glob("*.txt"))
	return "".join(f"{name}\n" for name in concepts)


def _commit_all(root: Path, *, message: str) -> None:
	_git("add", "-A", root=root)
	_git("commit", "-q", "-m", message, root=root)


def _add_concept(root: Path, *, name: str) -> None:
	_write(root, rel=f"concepts/{name}.txt", text=name)
	_write(root, rel=_INDEX, text=_render_index(root))
	_commit_all(root, message=f"add {name}")


def _on_staging_branch(root: Path, *, change) -> None:
	# Commits to the `@Staging Branch` through a second folder, since it is open in none.
	side = root.parent / f"{root.name}-staging"
	if not side.exists():
		_git("worktree", "add", "-q", str(side), "staging", root=root)
	change(side)
	_git("worktree", "remove", "--force", str(side), root=root)


def _edit_readme(side: Path) -> None:
	_write(side, rel="README.md", text="one\nSTAGING\nthree\n")
	_commit_all(side, message="staging")


@pytest.fixture
def generators(monkeypatch: pytest.MonkeyPatch) -> list[str]:
	runs: list[str] = []

	def output_paths(**kwargs) -> list[Path]:
		return [py_bootstrap.GROVE_FOLDER_ROOT / _INDEX]

	def generate_all(**kwargs) -> dict:
		root = py_bootstrap.GROVE_FOLDER_ROOT
		text = (root / _INDEX).read_text(encoding="utf-8")
		assert "<<<<<<<" not in text, "a generator read a conflict marker"
		_write(root, rel=_INDEX, text=_render_index(root))
		runs.append(str(root))
		assert not version_control_py_module.merge_in_progress()
		before = _head(root)
		head = version_control_py_module.commit_paths([_INDEX], message="Cache", root=root)
		return {"head": head, "committed": head != before}

	sync = bring_staging_in_py_module.sync_probe_caches_py_module
	monkeypatch.setattr(sync, "output_paths", output_paths)
	monkeypatch.setattr(sync, "generate_all", generate_all)
	return runs


# What runs once work has arrived, in order.
_ARRIVAL = [
	"install_dependencies_py_script",
	"install_what_arrived_py_script",
	"check_a_grove_py_script",
]


class _Install:
	# The install that follows a merge, stood in for, since it would install into
	# the folder's own `.venv`. Each run is taken down with what it found.
	def __init__(self) -> None:
		self.runs: list[dict] = []
		self.writes: dict[str, str] = {}
		self.fails: str | None = None

	def run_py_script(self, name: str, *, root: Path, args=(), python=None) -> dict:
		with grove_version_control_py_module.merge_turn(root=root) as free:
			pass
		self.runs.append(
			{
				"name": name,
				"root": root,
				"merge_open": version_control_py_module.merge_in_progress(root=root),
				"turn_held": not free,
				"head": _head(root),
			}
		)
		for rel, text in self.writes.items():
			_write(root, rel=rel, text=text)
		if self.fails is not None and name == _ARRIVAL[0]:
			raise bring_staging_in_py_module.install_what_arrived_py_module.create_a_grove_py_module.CreateAGroveError(
				f"{name} failed in {root}: {self.fails}"
			)
		return {"mode": "lock"}


@pytest.fixture
def install(monkeypatch: pytest.MonkeyPatch) -> _Install:
	stood_in = _Install()
	monkeypatch.setattr(
		bring_staging_in_py_module.install_what_arrived_py_module.create_a_grove_py_module, "run_py_script", stood_in.run_py_script
	)
	return stood_in


@pytest.fixture
def grove(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch, generators: list[str], install: _Install
) -> Path:
	for role in ("AUTHOR", "COMMITTER"):
		monkeypatch.setenv(f"GIT_{role}_NAME", "t")
		monkeypatch.setenv(f"GIT_{role}_EMAIL", "t@t")
	root = tmp_path / "grove"
	root.mkdir()
	_git("init", "-q", "-b", "main", root=root)
	_write(root, rel="README.md", text="one\ntwo\nthree\n")
	_write(root, rel="Subconcepts/Cultivar/Instances/P/Grove Version Control/Grove Version Control.mdai", text=(
		"# Grove Version Control\n\n---\n\n## Provides a `@Heading Hook`\n\n### Regenerates After a Commit\n"
	))
	_write(root, rel="Subconcepts/Cultivar/Instances/P/Sync Probe Caches/Sync Probe Caches.mdai", text=(
		"# Sync Probe Caches\n\n---\n\n## Regenerates After a Commit\n\n"
		"`@Grove Version Control - Provides a Heading Hook - Regenerates After a Commit`\n"
	))
	_write(root, rel=_INDEX, text="")
	_commit_all(root, message="root")
	_git("branch", "staging", root=root)
	_git("switch", "-q", "-c", "dev", root=root)
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", root)
	return root


def test_a_folder_that_holds_the_staging_branch_is_left_as_it_is(grove: Path, install: _Install) -> None:
	_add_concept(grove, name="alpha")
	head = _head(grove)
	result = bring_staging_in_py_module.bring_staging_in()
	assert result["status"] == "current"
	assert result["ok"] is True
	assert _head(grove) == head
	assert install.runs == []


def test_a_folder_with_no_commit_of_its_own_fast_forwards(
	grove: Path, generators: list[str], install: _Install
) -> None:
	_on_staging_branch(grove, change=lambda side: _add_concept(side, name="alpha"))
	result = bring_staging_in_py_module.bring_staging_in()
	assert result["status"] == "brought_in"
	assert result["fast_forward"] is True
	assert _head(grove) == _head(grove, ref="staging")
	assert result["changed"] == ["concepts/alpha.txt", _INDEX]
	assert generators == []
	assert [run["name"] for run in install.runs] == _ARRIVAL
	assert [step["state"] for step in result["steps"]] == ["done", "done"]
	assert result["left_changed"] == []


def test_what_arrived_is_installed_once_the_merge_has_concluded_and_within_the_turn(
	grove: Path, install: _Install
) -> None:
	_on_staging_branch(grove, change=lambda side: _add_concept(side, name="alpha"))
	_add_concept(grove, name="beta")
	result = bring_staging_in_py_module.bring_staging_in()
	assert result["status"] == "brought_in"
	assert result["fast_forward"] is False
	assert install.runs == [
		{"name": name, "root": grove, "merge_open": False, "turn_held": True, "head": result["head"]}
		for name in _ARRIVAL
	]


def test_an_install_that_fails_is_reported_and_what_was_brought_in_stays(
	grove: Path, install: _Install
) -> None:
	_on_staging_branch(grove, change=lambda side: _add_concept(side, name="alpha"))
	_add_concept(grove, name="beta")
	install.writes = {"README.md": "written by the install\n"}
	install.fails = "pip install failed.\nNo matching distribution for seedlib==2.0"
	result = bring_staging_in_py_module.bring_staging_in()
	assert result["status"] == "unfinished"
	assert result["ok"] is False
	assert "\n" not in result["reason"]
	assert "No matching distribution for seedlib==2.0" in result["reason"]
	assert "`pycli install_dependencies_py_script`" in result["reason"]
	assert result["left_changed"] == ["README.md"]
	# What was brought in stays, merged and committed.
	assert result["changed"] == ["concepts/alpha.txt", _INDEX]
	assert _head(grove) == result["head"]
	assert _git("merge-base", "--is-ancestor", "staging", "HEAD", root=grove) == ""
	assert not version_control_py_module.merge_in_progress()


def test_what_the_install_left_uncommitted_is_named_and_nothing_of_anyone_elses(
	grove: Path, install: _Install
) -> None:
	_on_staging_branch(grove, change=lambda side: _add_concept(side, name="alpha"))
	_write(grove, rel="notes.txt", text="mid-edit, someone else's")
	install.writes = {"README.md": "a lock file the install resolved again\n", "notes.txt": "rewritten"}
	result = bring_staging_in_py_module.bring_staging_in()
	assert result["status"] == "brought_in"
	assert result["left_changed"] == ["README.md"]


def test_a_generated_conflict_settles_itself(grove: Path, generators: list[str]) -> None:
	_on_staging_branch(grove, change=lambda side: _add_concept(side, name="alpha"))
	_add_concept(grove, name="beta")
	result = bring_staging_in_py_module.bring_staging_in()
	assert result["status"] == "brought_in"
	assert result["fast_forward"] is False
	assert result["regenerated"] is True
	assert not version_control_py_module.merge_in_progress()
	# The index holds each `@Concept`, as regenerating it gives, and is committed.
	assert (grove / _INDEX).read_text(encoding="utf-8") == "alpha.txt\nbeta.txt\n"
	assert _git("status", "--porcelain", root=grove) == ""
	assert result["cache_commit"] == _head(grove)
	assert _git("diff", "--name-only", "HEAD^", "HEAD", root=grove).splitlines() == [_INDEX]
	parents = _git("rev-list", "--parents", "-n", "1", "HEAD^", root=grove).split()
	assert _git("log", "-1", "--format=%s", "HEAD^", root=grove).strip() == "Merge branch 'staging' into dev"
	assert len(parents) == 3
	assert parents[2] == _head(grove, ref="staging")
	assert "concepts/alpha.txt" in result["changed"]
	assert generators == [str(grove)]


def test_an_authored_conflict_opens_nothing_unasked(grove: Path, install: _Install) -> None:
	_on_staging_branch(grove, change=_edit_readme)
	_write(grove, rel="README.md", text="one\nDEV\nthree\n")
	_commit_all(grove, message="dev")
	head = _head(grove)

	result = bring_staging_in_py_module.bring_staging_in()
	assert result["status"] == "conflict"
	assert result["ok"] is False
	assert result["conflicts"] == ["README.md"]
	assert "README.md" in result["reason"]
	assert not version_control_py_module.merge_in_progress()
	assert _head(grove) == head
	assert _git("status", "--porcelain", root=grove) == ""

	opened = bring_staging_in_py_module.bring_staging_in(open_merge=True)
	assert opened["status"] == "opened"
	assert opened["conflicts"] == ["README.md"]
	assert version_control_py_module.merge_in_progress()

	refused = bring_staging_in_py_module.conclude_merge()
	assert refused["status"] == "unresolved"
	assert refused["conflicts"] == ["README.md"]
	assert version_control_py_module.merge_in_progress()
	assert install.runs == []

	_write(grove, rel="README.md", text="one\nBOTH\nthree\n")
	concluded = bring_staging_in_py_module.conclude_merge()
	assert concluded["status"] == "brought_in"
	assert not version_control_py_module.merge_in_progress()
	assert _git("show", "HEAD:README.md", root=grove) == "one\nBOTH\nthree\n"
	assert _git("merge-base", "--is-ancestor", "staging", "HEAD", root=grove) == ""
	# A concluded open merge is installed as one concluded at once is.
	assert [(run["merge_open"], run["turn_held"], run["head"]) for run in install.runs] == [
		(False, True, concluded["head"])
	] * len(_ARRIVAL)


def test_a_later_landing_does_not_change_what_the_reviewed_merge_brings_in(
	grove: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
	_on_staging_branch(grove, change=lambda side: _add_concept(side, name="first"))
	reviewed = _head(grove, ref="staging")
	_add_concept(grove, name="local")
	preview = version_control_merge_py_module.preview_merge

	def meanwhile(**kwargs):
		result = preview(**kwargs)
		monkeypatch.setattr(version_control_merge_py_module, "preview_merge", preview)
		_on_staging_branch(grove, change=lambda side: _add_concept(side, name="later"))
		return result

	monkeypatch.setattr(version_control_merge_py_module, "preview_merge", meanwhile)
	result = bring_staging_in_py_module.bring_staging_in()
	assert result["status"] == "brought_in"
	assert result["staging_branch"] == reviewed
	assert _head(grove, ref="staging") != reviewed
	assert _head(grove, ref="HEAD^^2") == reviewed
	assert (grove / "concepts/first.txt").exists()
	assert not (grove / "concepts/later.txt").exists()


def test_a_conflict_the_preview_missed_opens_nothing_unasked(
	grove: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
	# Even a mistaken preview cannot excuse an unresolved conflict.
	_on_staging_branch(grove, change=_edit_readme)
	_write(grove, rel="README.md", text="one\nDEV\nthree\n")
	_commit_all(grove, message="dev")
	head = _head(grove)
	monkeypatch.setattr(version_control_merge_py_module, "preview_merge", lambda **_: ("HEAD", []))

	result = bring_staging_in_py_module.bring_staging_in()
	assert result["status"] == "conflict"
	assert result["conflicts"] == ["README.md"]
	assert not version_control_py_module.merge_in_progress()
	assert _head(grove) == head
	assert _git("status", "--porcelain", root=grove) == ""
	assert (grove / "README.md").read_text(encoding="utf-8") == "one\nDEV\nthree\n"

	opened = bring_staging_in_py_module.bring_staging_in(open_merge=True)
	assert opened["status"] == "opened"
	assert opened["conflicts"] == ["README.md"]
	assert version_control_py_module.merge_in_progress()


def test_a_marker_added_by_a_raw_git_add_is_still_refused(grove: Path) -> None:
	_on_staging_branch(grove, change=_edit_readme)
	_write(grove, rel="README.md", text="one\nDEV\nthree\n")
	_commit_all(grove, message="dev")
	bring_staging_in_py_module.bring_staging_in(open_merge=True)
	_git("add", "README.md", root=grove)
	refused = bring_staging_in_py_module.conclude_merge()
	assert refused["status"] == "unresolved"
	assert version_control_py_module.merge_in_progress()
	_write(grove, rel="README.md", text="one\nBOTH\nthree\n")
	assert bring_staging_in_py_module.conclude_merge()["status"] == "brought_in"
	assert _git("show", "HEAD:README.md", root=grove) == "one\nBOTH\nthree\n"


def test_an_opened_merge_keeps_no_marker_in_a_generated_file(grove: Path) -> None:
	def on_staging_branch(side: Path) -> None:
		_write(side, rel="README.md", text="one\nSTAGING\nthree\n")
		_add_concept(side, name="alpha")

	_on_staging_branch(grove, change=on_staging_branch)
	_write(grove, rel="README.md", text="one\nDEV\nthree\n")
	_add_concept(grove, name="beta")

	opened = bring_staging_in_py_module.bring_staging_in(open_merge=True)
	assert opened["conflicts"] == ["README.md"]
	# The folder's own side, while the merge waits on the `@Agent`.
	assert (grove / _INDEX).read_text(encoding="utf-8") == "beta.txt\n"

	_write(grove, rel="README.md", text="one\nBOTH\nthree\n")
	concluded = bring_staging_in_py_module.conclude_merge()
	assert concluded["status"] == "brought_in"
	assert _git("show", f"HEAD:{_INDEX}", root=grove) == "alpha.txt\nbeta.txt\n"


def test_an_open_merge_is_aborted_and_loses_no_other_edit(grove: Path, install: _Install) -> None:
	_on_staging_branch(grove, change=_edit_readme)
	_write(grove, rel="README.md", text="one\nDEV\nthree\n")
	_commit_all(grove, message="dev")
	head = _head(grove)
	bring_staging_in_py_module.bring_staging_in(open_merge=True)
	_write(grove, rel="notes.txt", text="kept")

	aborted = bring_staging_in_py_module.abort_merge()
	assert aborted["status"] == "aborted"
	assert not version_control_py_module.merge_in_progress()
	assert _head(grove) == head
	assert (grove / "notes.txt").read_text(encoding="utf-8") == "kept"
	assert install.runs == []


def test_a_second_merge_is_refused_while_one_is_open(grove: Path) -> None:
	_on_staging_branch(grove, change=_edit_readme)
	_write(grove, rel="README.md", text="one\nDEV\nthree\n")
	_commit_all(grove, message="dev")
	bring_staging_in_py_module.bring_staging_in(open_merge=True)
	result = bring_staging_in_py_module.bring_staging_in()
	assert result["status"] == "merge_open"
	assert result["ok"] is False


def test_an_uncommitted_edit_the_staging_branch_also_changed_blocks_it(grove: Path) -> None:
	_on_staging_branch(grove, change=_edit_readme)
	_add_concept(grove, name="beta")
	_write(grove, rel="README.md", text="one\nmid-edit\nthree\n")
	_write(grove, rel="unrelated.txt", text="untracked and unrelated")
	head = _head(grove)

	result = bring_staging_in_py_module.bring_staging_in()
	assert result["status"] == "blocked"
	assert result["blocking"] == ["README.md"]
	assert not version_control_py_module.merge_in_progress()
	assert _head(grove) == head
	assert (grove / "README.md").read_text(encoding="utf-8") == "one\nmid-edit\nthree\n"


def test_a_file_add_holds_blocks_it(grove: Path) -> None:
	_on_staging_branch(grove, change=lambda side: _add_concept(side, name="alpha"))
	_write(grove, rel="added.txt", text="added by another actor")
	_git("add", "added.txt", root=grove)
	result = bring_staging_in_py_module.bring_staging_in()
	assert result["status"] == "blocked"
	assert result["blocking"] == ["added.txt"]
	assert _git("diff", "--cached", "--name-only", root=grove).split() == ["added.txt"]


@pytest.mark.parametrize("own_commit", [True, False])
def test_a_file_git_does_not_track_at_an_arriving_path_opens_nothing(
	grove: Path, own_commit: bool
) -> None:
	# Git writes a tracked file over an ignored one without a word, whether
	# the merge is a true one or a fast-forward.
	(grove / ".git" / "info" / "exclude").write_text("local.cfg\n", encoding="utf-8")
	_write(grove, rel="local.cfg", text="mine alone\n")

	def track_it(side: Path) -> None:
		_write(side, rel="local.cfg", text="shared\n")
		_git("add", "-f", "local.cfg", root=side)
		_git("commit", "-q", "-m", "a shared config", root=side)

	_on_staging_branch(grove, change=track_it)
	if own_commit:
		_add_concept(grove, name="beta")
	head = _head(grove)
	result = bring_staging_in_py_module.bring_staging_in()
	assert result["status"] == "in_the_way"
	assert result["ok"] is False
	assert result["in_the_way"] == ["local.cfg"]
	assert "local.cfg" in result["reason"]
	assert not version_control_py_module.merge_in_progress()
	assert _head(grove) == head
	assert (grove / "local.cfg").read_text(encoding="utf-8") == "mine alone\n"


def test_a_tree_that_cannot_regenerate_concludes_with_its_own_side(
	grove: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
	_on_staging_branch(grove, change=lambda side: _add_concept(side, name="alpha"))
	_add_concept(grove, name="beta")

	def broken(**kwargs) -> dict:
		raise RuntimeError("a sibling `@Mdai Heading` already matches 'Shared Stem'")

	monkeypatch.setattr(
		bring_staging_in_py_module.sync_probe_caches_py_module, "generate_all", broken
	)
	result = bring_staging_in_py_module.bring_staging_in()
	assert result["status"] == "brought_in"
	assert result["regenerated"] is False
	assert "Shared Stem" in result["regenerate_error"]
	assert "sync_probe_caches_py_script" in result["regenerate_error"]
	assert not version_control_py_module.merge_in_progress()
	assert _git("show", f"HEAD:{_INDEX}", root=grove) == "beta.txt\n"


def test_a_work_grove_runs_bring_staging_in_as_the_primary_grove_does(
	grove: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
	work_grove = grove / ".worktrees" / "alpha"
	_git("worktree", "add", "-q", "-b", "work/alpha", str(work_grove), "staging", root=grove)
	assert (work_grove / ".git").is_file()
	_on_staging_branch(grove, change=lambda side: _add_concept(side, name="alpha"))
	_add_concept(work_grove, name="beta")
	grove_head = _head(grove)
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", work_grove)

	result = bring_staging_in_py_module.bring_staging_in()
	assert result["status"] == "brought_in"
	assert result["version_control_branch"] == "work/alpha"
	assert (work_grove / _INDEX).read_text(encoding="utf-8") == "alpha.txt\nbeta.txt\n"
	assert _head(grove) == grove_head


def _reads_the_folder_a_moment_early(monkeypatch: pytest.MonkeyPatch) -> None:
	# The run that reads the folder next sees it as it was a moment before
	# another run opened its merge: no merge open, nothing added or changed.
	for module, name, before in (
		(version_control_py_module, "merge_in_progress", False),
		(version_control_merge_py_module, "merge_blockers", []),
	):
		real = getattr(module, name)
		asked: list[bool] = []

		def read(*args, real=real, before=before, asked=asked, **kwargs):
			if not asked:
				asked.append(True)
				return before
			return real(*args, **kwargs)

		monkeypatch.setattr(module, name, read)


def test_a_second_run_waits_on_the_first_mid_merge(
	grove: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
	_on_staging_branch(grove, change=lambda side: _add_concept(side, name="alpha"))
	_add_concept(grove, name="beta")
	sync = bring_staging_in_py_module.sync_probe_caches_py_module
	first_generate = sync.generate_all
	others: list[dict] = []

	def run(start) -> dict:
		# The first run reads a raise from its generator as a regenerate
		# error, so each is kept here to be seen.
		try:
			return start()
		except Exception as exc:
			return {"status": f"raised: {exc}"}

	def generate_all(**kwargs) -> dict:
		# The first run has committed and is regenerating when the others start.
		if not others:
			with monkeypatch.context() as patch:
				_reads_the_folder_a_moment_early(patch)
				others.append(run(bring_staging_in_py_module.bring_staging_in))
			others.append(run(bring_staging_in_py_module.conclude_merge))
			others.append(run(bring_staging_in_py_module.abort_merge))
		return first_generate()

	monkeypatch.setattr(sync, "generate_all", generate_all)
	result = bring_staging_in_py_module.bring_staging_in()
	assert [other["status"] for other in others] == ["busy", "busy", "busy"]
	assert all(other["ok"] is False and other["reason"] for other in others)
	assert result["status"] == "brought_in"
	assert result["regenerated"] is True
	assert not version_control_py_module.merge_in_progress()
	assert _git("show", f"HEAD:{_INDEX}", root=grove) == "alpha.txt\nbeta.txt\n"
	assert _git("status", "--porcelain", root=grove) == ""


def test_a_merge_another_opened_is_never_taken_for_its_own(
	grove: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
	_on_staging_branch(grove, change=lambda side: _add_concept(side, name="alpha"))
	_add_concept(grove, name="beta")
	head = _head(grove)
	subprocess.run(
		["git", "-C", str(grove), "merge", "--no-commit", "--no-ff", "staging"],
		capture_output=True,
	)
	assert version_control_py_module.merge_in_progress()
	_reads_the_folder_a_moment_early(monkeypatch)
	with pytest.raises(RuntimeError, match="refused to start"):
		bring_staging_in_py_module.bring_staging_in()
	assert version_control_py_module.merge_in_progress()
	assert _head(grove) == head


def test_a_run_that_raises_aborts_the_merge_it_opened(
	grove: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
	_on_staging_branch(grove, change=lambda side: _add_concept(side, name="alpha"))
	_add_concept(grove, name="beta")
	head = _head(grove)

	def fails(base: dict, **_: object) -> dict:
		raise RuntimeError("git commit failed: boom")

	monkeypatch.setattr(grove_version_control_py_module, "_conclude", fails)
	with pytest.raises(RuntimeError, match="boom. The merge it had opened was aborted"):
		bring_staging_in_py_module.bring_staging_in()
	assert not version_control_py_module.merge_in_progress()
	assert _head(grove) == head
	assert _git("status", "--porcelain", root=grove) == ""


def test_each_folder_takes_its_own_turns(grove: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	work_grove = grove / ".worktrees" / "alpha"
	_git("worktree", "add", "-q", "-b", "work/alpha", str(work_grove), "staging", root=grove)
	_on_staging_branch(grove, change=lambda side: _add_concept(side, name="alpha"))
	with grove_version_control_py_module.merge_turn() as mine:
		assert mine is True
		assert bring_staging_in_py_module.bring_staging_in()["status"] == "busy"
		monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", work_grove)
		assert bring_staging_in_py_module.bring_staging_in()["status"] == "brought_in"
		monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", grove)
	assert bring_staging_in_py_module.bring_staging_in()["status"] == "brought_in"


_HOLDS_THE_TURN = """
import sys
import time
from pathlib import Path

sys.path.insert(0, sys.argv[1])
import py_bootstrap
import grove_version_control_py_module

py_bootstrap.GROVE_FOLDER_ROOT = Path(sys.argv[2])
with grove_version_control_py_module.merge_turn() as mine:
	print(mine, flush=True)
	time.sleep(120)
"""


def test_a_run_that_dies_holds_up_no_other(grove: Path) -> None:
	_on_staging_branch(grove, change=lambda side: _add_concept(side, name="alpha"))
	held = subprocess.Popen(
		[sys.executable, "-c", _HOLDS_THE_TURN, str(_REAL_ROOT), str(grove)],
		cwd=_REAL_ROOT,
		stdout=subprocess.PIPE,
		text=True,
	)
	try:
		assert held.stdout is not None
		assert held.stdout.readline().strip() == "True"
		assert bring_staging_in_py_module.bring_staging_in()["status"] == "busy"
	finally:
		held.kill()
		held.wait()
	assert bring_staging_in_py_module.bring_staging_in()["status"] == "brought_in"
	assert _git("status", "--porcelain", "--ignored", root=grove) == ""


def test_a_grove_without_the_staging_branch_is_refused(grove: Path) -> None:
	_git("branch", "-m", "staging", "trunk", root=grove)
	with pytest.raises(RuntimeError, match="no `@Staging Branch`"):
		bring_staging_in_py_module.bring_staging_in()


def _remote(grove: Path) -> Path:
	# A bare `@Version Control Repository` `grove` calls `origin`, holding what `grove` holds now.
	remote = grove.parent / "remote.git"
	_git("clone", "-q", "--bare", str(grove), str(remote), root=grove)
	_git("remote", "add", "origin", str(remote), root=grove)
	return remote


def _land_elsewhere(remote: Path, *, name: str) -> str:
	# A `@Landing` from another `@Machine`: a second clone commits to the `@Staging Branch`
	# and pushes it.
	other = remote.parent / "other"
	_git("clone", "-q", "-b", "staging", str(remote), str(other), root=remote.parent)
	_add_concept(other, name=name)
	_git("push", "-q", "origin", "staging", root=other)
	return _head(other)


def test_a_grove_with_no_remote_is_not_asked_to_fetch(grove: Path) -> None:
	result = bring_staging_in_py_module.bring_staging_in()
	assert result["status"] == "current"
	assert "fetched" not in result
	assert "fetch_error" not in result


def test_the_staging_branch_follows_the_remote_before_it_is_brought_in(grove: Path) -> None:
	remote = _remote(grove)
	landed = _land_elsewhere(remote, name="alpha")
	result = bring_staging_in_py_module.bring_staging_in()
	assert result["status"] == "brought_in"
	assert result["fetched"] is True
	assert "fetch_error" not in result
	assert result["staging_branch"] == landed
	assert _head(grove, ref="staging") == landed
	assert _head(grove) == landed
	# `@Bring Staging In` leaves the `@Main Branch` alone.
	assert _head(grove, ref="main") != landed


def test_a_remote_out_of_reach_is_said_in_one_line_and_the_local_staging_branch_comes_in(
	grove: Path,
) -> None:
	_git("remote", "add", "origin", str(grove.parent / "nowhere.git"), root=grove)
	_on_staging_branch(grove, change=lambda side: _add_concept(side, name="alpha"))
	result = bring_staging_in_py_module.bring_staging_in()
	assert result["status"] == "brought_in"
	assert result["fetched"] is False
	assert "\n" not in result["fetch_error"]
	assert result["fetch_error"].startswith("The `@Staging Branch` did not follow `origin`")
	# Git's own reason, and none of the advice it prints after it.
	assert "does not appear to be a git repository" in result["fetch_error"]
	assert _head(grove) == _head(grove, ref="staging")


def test_a_remote_that_never_answers_is_given_up_on(
	grove: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
	_remote(grove)
	real_run = subprocess.run

	def run(command_line, **kwargs):
		if "fetch" in command_line:
			raise subprocess.TimeoutExpired(command_line, kwargs["timeout"])
		return real_run(command_line, **kwargs)

	monkeypatch.setattr(subprocess, "run", run)
	result = bring_staging_in_py_module.bring_staging_in()
	assert result["status"] == "current"
	assert result["fetched"] is False
	assert "gave no answer" in result["fetch_error"]


def test_a_sign_in_held_in_the_remote_address_stays_out_of_the_report(
	grove: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
	_remote(grove)
	real_run = subprocess.run

	def run(command_line, **kwargs):
		if "fetch" in command_line:
			return subprocess.CompletedProcess(
				command_line, 128, stdout="", stderr="fatal: unable to access 'https://me:s3cret@host.invalid/grove.git/': Could not resolve host: host.invalid\n"
			)
		return real_run(command_line, **kwargs)

	monkeypatch.setattr(subprocess, "run", run)
	result = bring_staging_in_py_module.bring_staging_in()
	assert "s3cret" not in result["fetch_error"]
	assert "https://host.invalid/grove.git/" in result["fetch_error"]
	assert "Could not resolve host" in result["fetch_error"]


def test_a_staging_branch_that_parted_from_the_remote_is_never_forced(grove: Path) -> None:
	remote = _remote(grove)
	_land_elsewhere(remote, name="alpha")
	_on_staging_branch(grove, change=lambda side: _add_concept(side, name="beta"))
	local = _head(grove, ref="staging")
	result = bring_staging_in_py_module.bring_staging_in()
	assert result["fetched"] is False
	assert "non-fast-forward" in result["fetch_error"]
	assert _head(grove, ref="staging") == local
	assert result["status"] == "brought_in"


def test_a_clone_with_no_staging_branch_of_its_own_takes_the_remote_one(grove: Path) -> None:
	remote = _remote(grove)
	landed = _land_elsewhere(remote, name="alpha")
	_git("branch", "-D", "staging", root=grove)
	result = bring_staging_in_py_module.bring_staging_in()
	assert result["fetched"] is True
	assert result["status"] == "brought_in"
	assert _head(grove, ref="staging") == landed


_OLD = "Subconcepts/Cultivar/Instances/P/Old"
_NEW = "Subconcepts/Cultivar/Instances/P/New"


def test_an_artifacts_folder_left_at_an_emptied_path_is_named_and_not_moved(grove: Path) -> None:
	_write(grove, rel=f"{_OLD}/Old.mdai", text="# Old\n")
	_write(grove, rel=f"{_OLD}/Subconcepts/Inner/Inner.mdai", text="# Inner\n")
	_write(grove, rel="Subconcepts/Cultivar/Instances/P/Kept/Kept.mdai", text="# Kept\n")
	_commit_all(grove, message="concepts")
	_git("branch", "-f", "staging", "HEAD", root=grove)
	(grove / ".git" / "info" / "exclude").write_text("Artifacts/\n", encoding="utf-8")
	note = _write(grove, rel=f"{_OLD}/Artifacts/Note/Note.mdai", text="# Note\n")
	inner = _write(grove, rel=f"{_OLD}/Subconcepts/Inner/Artifacts/Card/Card.mdai", text="# Card\n")
	_write(grove, rel="Subconcepts/Cultivar/Instances/P/Kept/Artifacts/Stays/Stays.mdai", text="# Stays\n")

	def rename(side: Path) -> None:
		_git("mv", _OLD, _NEW, root=side)
		_git("mv", f"{_NEW}/Old.mdai", f"{_NEW}/New.mdai", root=side)
		_commit_all(side, message="rename")

	_on_staging_branch(grove, change=rename)
	result = bring_staging_in_py_module.bring_staging_in()
	assert result["status"] == "brought_in"
	assert result["stranded_artifacts"] == [
		f"{_OLD}/Artifacts",
		f"{_OLD}/Subconcepts/Inner/Artifacts",
	]
	assert note.is_file() and inner.is_file()
	assert not (grove / _NEW / "Artifacts").exists()


def test_a_merge_that_empties_no_path_strands_nothing(grove: Path) -> None:
	_on_staging_branch(grove, change=lambda side: _add_concept(side, name="alpha"))
	result = bring_staging_in_py_module.bring_staging_in()
	assert result["stranded_artifacts"] == []

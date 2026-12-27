import os
from pathlib import Path
from tempfile import TemporaryDirectory

import py_bootstrap
import concept_reference_py_module
import grove_version_control_py_module
import orchard_py_module
import version_control_branch_py_module
import version_control_py_module
import version_control_repository_py_module
import version_control_worktree_py_module


# Only the home of this machine belongs in the outer history.
_IGNORE = """/Attributes/Heirloom Grove/
/Subconcepts/Grove/Instances/*
!/Subconcepts/Grove/Instances/.gitkeep
.env
.env.*
*-env
.cache/
**/Artifacts/
"""

_INSTRUCTIONS = """These directions apply only at this root. Inside a Grove use its own AGENTS.md.

For setup, a new application or a return to work, open the serving copy's
[Plant One](Attributes/Heirloom%20Grove/README.md#plant-one) and follow its link
to Set Up an Orchard Skill.mdai. Run pycli inside the chosen copy.
The serving copy stays as shipped. Work belongs under Subconcepts/Grove/Instances.
Keep changes here local to this machine.
"""


def _home(root: Path) -> Path:
	if any(key in os.environ for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE")):
		raise ValueError("Use a shell where Git finds the repository from the current folder.")
	home = root.parent.parent
	if (
		root != orchard_py_module.heirloom_folder(home)
		or root.resolve() != root
		or not orchard_py_module.is_grove(root)
		or not (root / ".git").is_dir()
		or (root / ".git").is_symlink()
		or version_control_worktree_py_module.worktree_root(root=root) != root
		or version_control_branch_py_module.current_version_control_branch(root=root)
		not in orchard_py_module.HEIRLOOM_CHANNELS
		or not version_control_repository_py_module.has_commits(root=root)
	):
		raise ValueError("Run in the serving clone at Attributes/Heirloom Grove on main or staging.")
	name = home.name
	if (
		not concept_reference_py_module.is_concept_name_shape(name) or name.strip() != name or "  " in name
		or name.casefold() == root.name.casefold()
	):
		raise ValueError("Give the Orchard its own name under `@Orchard Standard - Named Files` before installation.")
	return home


def _files(home: Path, *, purpose: str | None) -> dict[Path, str]:
	name = home.name
	files = {
		home / ".gitignore": _IGNORE,
		home / "AGENTS.md": _INSTRUCTIONS,
		home / "README.md": (
			f"# {name}\n\n"
			"The copy in [`Attributes/Heirloom Grove`](Attributes/Heirloom%20Grove/README.md#plant-one) "
			"serves this computer. "
			"Each application you work on has its own repository under `Subconcepts/Grove/Instances`.\n\n"
			"Ask your agent here to finish setup, start an application or reopen one. "
			"Include the repository link if you have one.\n"
		),
		orchard_py_module.groves_folder(home) / ".gitkeep": "",
		orchard_py_module.promise_facet_path(home): (
			f"# {name}\n\n"
			"The `@Heirloom` coordinates the services shared by the applications on this `@Machine`. "
			"Each `@Grove` keeps its own work, settings and history.\n"
		),
	}
	if purpose is not None:
		if not purpose.strip() or len(purpose.splitlines()) != 1 or "\x00" in purpose:
			raise ValueError("Give the purpose in one line or omit --purpose.")
		files[orchard_py_module.charter_path(home)] = f"# {name} Charter\n\n---\n\n## Framing\n\n{purpose.strip()}\n"
	return files


def _check_destination(home: Path, *, root: Path, files: dict[Path, str]) -> None:
	# A retry may find a prefix of the files from this exact request.
	# Never descend into the clone, another application or a linked folder.
	folders = {root.parent, *(parent for path in files for parent in path.parents if home in parent.parents)}
	for folder in (home, *sorted(folders)):
		if not folder.exists():
			continue
		for child in folder.iterdir():
			if not child.is_symlink():
				if child == root or (child in folders and child.is_dir()):
					continue
				if child in files and child.is_file() and child.read_bytes() == files[child].encode():
					continue
			raise ValueError(f"Leave the existing path in place and check the destination: {child}")


def start(*, purpose: str | None = None, root: Path | None = None) -> dict:
	grove = root or py_bootstrap.GROVE_FOLDER_ROOT
	home = _home(grove)
	files = _files(home, purpose=purpose)
	repository = version_control_worktree_py_module.worktree_root(root=home)
	if repository is not None:
		if repository == home and not (home / ".git").is_symlink():
			commit = version_control_py_module.current_commit(root=home)
			if all(
				version_control_py_module.text_at(path.relative_to(home).as_posix(), commit=commit, root=home) == text
				and not path.is_symlink() and path.resolve() == path and path.is_file() and path.read_bytes() == text.encode()
				for path, text in files.items()
			):
				return {"orchard": str(home), "commit": commit, "created": False}
		raise ValueError(f"An existing repository covers {home}. Check it before resuming setup.")
	_check_destination(home, root=grove, files=files)

	# Make the commit apart from the clone. A failed commit (for example,
	# a missing author) leaves the destination ready for the next attempt.
	with TemporaryDirectory(dir=home) as folder:
		staging = Path(folder)
		version_control_repository_py_module.start_repository(grove_version_control_py_module.MAIN_BRANCH, root=staging)
		paths = []
		for path, text in files.items():
			relative = path.relative_to(home)
			staged = staging / relative
			staged.parent.mkdir(parents=True, exist_ok=True)
			staged.write_text(text, encoding="utf-8")
			paths.append(relative.as_posix())
		commit = version_control_py_module.commit_paths(paths, message="Start the local Orchard", root=staging)
		for path, text in files.items():
			path.parent.mkdir(parents=True, exist_ok=True)
			if path.resolve() != path:
				raise ValueError(f"Expected a local file at {path}.")
			try:
				with path.open("x", encoding="utf-8") as target:
					target.write(text)
			except FileExistsError:
				if not path.is_file() or path.read_bytes() != text.encode():
					raise
		if (home / ".git").exists() or (home / ".git").is_symlink():
			raise ValueError(f"A repository appeared in {home} during setup.")
		(staging / ".git").rename(home / ".git")
	return {"orchard": str(home), "commit": commit, "created": True}

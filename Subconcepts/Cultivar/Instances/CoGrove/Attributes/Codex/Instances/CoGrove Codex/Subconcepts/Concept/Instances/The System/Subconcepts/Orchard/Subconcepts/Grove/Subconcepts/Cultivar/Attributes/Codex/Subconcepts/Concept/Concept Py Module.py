import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import py_bootstrap

import concept_reference_py_module
import concept_shell_py_module
import mdai_file_py_module
import cultivar_py_module
import py_lib_py_module

_PROMISE_FACET_PATH_RE = re.compile(
	r"^(.+)/([^/]+)/\2\.mdai$"
)

# A moved file contributes a `@Concept` stem rename when the `@Cultivar` walk
# treats that suffix as in-scope content.
_CONCEPT_RENAME_SUFFIXES = cultivar_py_module.WALK_SCOPE_SUFFIXES

# Each language in which code names a `@Facet` by `@Concept - Programmatic Name`.
_PROGRAMMATIC_NAME_SUFFIXES = (".py", ".ts")

_VARIANTS_COLLECTOR = "Variants"

_DEFAULT_FACET = "Promise Facet"
_DEFAULT_FACET_SLUG = py_lib_py_module.identifier_from_concept(_DEFAULT_FACET)

GROVE_FACET_EXTENSIONS = (".mdai", ".json")

# Filename extensions a parse may strip when the caller gives a file name.
_FILE_NAME_SUFFIXES = (
	".mdai",
	".py",
	".ts",
	".tsx",
	".md",
	".json",
	".js",
)




@dataclass(frozen=True)
class Concept:
	name: str
	path: Path = field(compare=False, hash=False)
	facet: str = _DEFAULT_FACET

	@classmethod
	def parse(
		cls,
		value: str | Path,
		*,
		facet: str | None = None,
	) -> Concept:
		token = _normalize_parse_token(value)
		if not token:
			raise RuntimeError("Concept.parse received an empty value")

		if token == "." or "/" in token or "\\" in token:
			name, facet_name, path = _parse_path_token(
				token, explicit_facet=facet
			)
		else:
			name, facet_name, path = _identity_from_stem(
				token, explicit_facet=facet
			)

		return cls(name=name, path=path, facet=facet_name)

	def to_string(self) -> str:
		if self.facet == _DEFAULT_FACET:
			return self.name
		return f"{self.name} {self.facet}"

	def to_concept_reference(self) -> str:
		return f"`@{self.to_string()}`"

	def to_programmatic(self) -> str:
		return py_lib_py_module.identifier_from_concept(self.to_string())

	def to_file_name(self) -> str:
		return self.path.name

	def to_file_path(self) -> Path:
		return self.path

	def to_folder_path(self) -> Path:
		return self.path.parent

	def collector(self, collector_name: str) -> Path:
		if collector_name not in cultivar_py_module.COLLECTOR_NAMES:
			raise RuntimeError(
				f"unknown collector {collector_name!r}; expected one of "
				f"{sorted(cultivar_py_module.COLLECTOR_NAMES)}"
			)
		return self.to_folder_path() / collector_name

	def sibling(self, facet: str) -> Concept:
		return Concept.parse(self.name, facet=facet)




def folder_ancestry(folder: tuple[str, ...], *, paths: frozenset[str] | None = None) -> tuple[str, ...]:
	# A folder's is-a ancestry is its trailing run of Variants/ hops —
	# the chain BREAKS at the first non-Variants hop (Subconcepts/,
	# Instances/, ... are composition or hold a `@Concept Kind - Record`,
	# never instanceof).
	# A run that starts at a `@Concept Shell` goes on from the `@Concept - Folder`
	# it resolves to, so a `@Variant` filed in another `@Codex` still reaches its root.
	names: list[str] = []
	joined: set[str] = set()
	while True:
		run = [folder[-1]]
		i = len(folder) - 1
		while i >= 2 and folder[i - 1] == _VARIANTS_COLLECTOR:
			run.insert(0, folder[i - 2])
			i -= 2
		names = run + names[1:]
		root = run[0]
		if root in joined or not concept_shell_py_module.is_concept_shell(folder[: i + 1]):
			return tuple(names)
		concept_folders = _concept_folders_by_name(paths).get(root, frozenset())
		if len(concept_folders) != 1:
			return tuple(names)
		joined.add(root)
		(folder,) = concept_folders


@lru_cache(maxsize=2)
def _concept_folders_by_name(paths: frozenset[str] | None) -> dict[str, frozenset[tuple[str, ...]]]:
	found: dict[str, set[tuple[str, ...]]] = {}
	for line in paths if paths is not None else cultivar_py_module.ecosystem_paths():
		parts = line.split("/")
		if len(parts) >= 2 and parts[-1] == f"{parts[-2]}.mdai":
			found.setdefault(parts[-2], set()).add(tuple(parts[:-1]))
	return {name: frozenset(folders) for name, folders in found.items()}


@lru_cache(maxsize=2)
def _concept_graph(paths: frozenset[str] | None = None) -> tuple[dict[str, list[str]], tuple[dict, ...]]:
	# Lenient build: an incoherent name is left out of the chains and
	# reported as a problem, so one bad folder does not blind every
	# caller that only needs the `@Facet` vocabulary.
	chain_folders_by_name: dict[str, set[tuple[str, ...]]] = {}
	concept_folders_by_name = _concept_folders_by_name(paths)
	for line in paths if paths is not None else cultivar_py_module.ecosystem_paths():
		parts = line.split("/")
		if len(parts) < 2:
			continue
		folder = tuple(parts[:-1])
		for i, component in enumerate(folder):
			if component != _VARIANTS_COLLECTOR:
				continue
			if i >= 1:
				parent_folder = folder[:i]
				chain_folders_by_name.setdefault(parent_folder[-1], set()).add(parent_folder)
			if i + 1 < len(folder):
				child_folder = folder[:i + 2]
				chain_folders_by_name.setdefault(child_folder[-1], set()).add(child_folder)

	all_concept_folders = frozenset(
		each for found in concept_folders_by_name.values() for each in found
	)
	chains: dict[str, list[str]] = {}
	problems: list[dict] = []
	for name, chain_folders in sorted(chain_folders_by_name.items()):
		concept_folders = concept_folders_by_name.get(name, frozenset())
		promise_facet_paths = sorted(concept_shell_py_module.promise_facet_path(f) for f in concept_folders)
		if not concept_folders:
			listed = ", ".join(sorted("/".join(f) for f in chain_folders))
			problems.append({
				"sentence": (
					f"@{name} is declared in a Variants/ chain ({listed}) but no "
					f"`{name}/{name}.mdai` exists anywhere in the `@Cultivar - Ecosystem`; "
					"a folder with no `@Promise Facet` in a Variants/ chain repeats a `@Concept` "
					"whose `@Promise Facet` is elsewhere"
				),
				"paths": sorted({
					path
					for chain_folder in chain_folders
					for path in concept_shell_py_module.nearest_promise_facet_path(
						chain_folder, concept_folders=all_concept_folders
					)
				}),
			})
			continue
		if len(concept_folders) > 1:
			listed = ", ".join(sorted("/".join(f) for f in concept_folders))
			problems.append({
				"sentence": (
					f"@{name} has a `@Concept - Folder` in two places ({listed}); exactly one folder "
					f"may hold `{name}.mdai`"
				),
				"paths": promise_facet_paths,
			})
			continue
		repeats = sorted(
			"/".join(f) for f in chain_folders - concept_folders
			if not concept_shell_py_module.is_concept_shell(f)
		)
		if repeats:
			problems.append({
				"sentence": (
					f"@{name} is declared again without its `@Promise Facet` ({', '.join(repeats)}); "
					"outside its `@Concept - Folder` a `@Concept` is declared only as a "
					"`@Concept Shell`, directly under Concept Shell/Instances/ in a `@Codex`"
				),
				"paths": promise_facet_paths,
			})
			continue
		chains[name] = [
			py_lib_py_module.identifier_from_concept(n)
			for n in folder_ancestry(next(iter(concept_folders)), paths=paths)
		]
	return chains, tuple(problems)


def concept_chains() -> dict[str, list[str]]:
	chains, problems = _concept_graph()
	if problems:
		raise RuntimeError(problems[0]["sentence"])
	return dict(chains)


def concept_graph_problems(*, paths: frozenset[str] | None = None) -> tuple[dict, ...]:
	return _concept_graph(paths)[1]


@lru_cache(maxsize=2)
def facet_chains(*, paths: frozenset[str] | None = None) -> dict[str, list[str]]:
	chains: dict[str, list[str]] = {}
	for name, chain in _concept_graph(paths)[0].items():
		if chain[0] != "facet":
			continue
		# `@Promise Facet` and `@Asset` carry no suffix under `@Facet Standard - Filename Convention`.
		if name in (_DEFAULT_FACET, "Asset"):
			continue
		chains[f" {name}"] = chain

	if not chains:
		raise RuntimeError(
			"no `@Facet` Variants found in the `@Grove` "
			"(`@Facet` heads no `@Variant - Family` in the `@Cultivar - Ecosystem`)"
		)
	return chains


# The `@Facet` vocabulary of the `@Cultivar - Ecosystem` — the suffixes of
# `@Facet Standard - Filename Convention`, not per-fixture. Built on first use, not at import, so importing
# `@Concept Py Module` asks for the file listing only on demand.
@lru_cache(maxsize=1)
def _facet_suffixes_by_length() -> tuple[str, ...]:
	return tuple(sorted(facet_chains(), key=len, reverse=True))


@lru_cache(maxsize=1)
def _facet_display_by_programmatic() -> dict[str, str]:
	display = {
		chain[-1]: suffix.lstrip(" ")
		for suffix, chain in facet_chains().items()
	}
	display["asset"] = "Asset"
	return display


def grove_promise_facet(*, paths: frozenset[str] | None = None) -> Path:
	root = py_bootstrap.GROVE_FOLDER_ROOT
	if paths is None:
		files = {path.name for path in root.iterdir() if path.name.endswith(GROVE_FACET_EXTENSIONS) and path.is_file()}
	else:
		files = {path for path in paths if "/" not in path and path.endswith(GROVE_FACET_EXTENSIONS)}
	stems = {Path(path).stem for path in files if path.endswith(".mdai")}
	if not stems:
		raise ValueError("Missing the application `@Promise Facet` at the root.")
	name = py_lib_py_module.primary_grove_folder().name
	if name in stems:
		return root / f"{name}.mdai"

	# A temporary checkout may lack the original folder name. A sibling
	# can supply it even when the name itself ends in a `@Facet` word.
	suffixes = tuple(facet_chains(paths=paths))
	candidates = [stem for stem in stems if not stem.endswith(suffixes)]
	if not candidates:
		siblings = {Path(path).stem for path in files}
		candidates = [stem for stem in stems if any(stem + suffix in siblings for suffix in suffixes)]
	if len(candidates) == 1:
		return root / f"{candidates[0]}.mdai"
	raise ValueError(f"Expected {name}.mdai or one application `@Promise Facet` at the root, found {sorted(stems)}")


def _folder_name(folder: Path) -> str:
	if folder == py_bootstrap.GROVE_FOLDER_ROOT:
		return grove_promise_facet().stem
	return folder.name


def path_to_concept(stem: str) -> Path:
	filename = f"{stem}{mdai_file_py_module.MDAI_SUFFIX}"
	matches = [
		line for line in py_lib_py_module.listed_paths(filename)
		if (line == filename and grove_promise_facet().name == filename)
		or (_PROMISE_FACET_PATH_RE.match(line) and line.endswith(f"/{stem}/{filename}"))
	]
	if len(matches) == 0:
		raise RuntimeError(f"no `@Concept` found for stem {stem!r}")
	if len(matches) > 1:
		raise RuntimeError(
			f"multiple paths for stem {stem!r} (stem collision?): {matches}"
		)
	concept_folder = (py_bootstrap.GROVE_FOLDER_ROOT / matches[0]).parent
	return concept_folder


def path_to_file(stem: str) -> Path:
	path = _file_for_stem(stem)
	if path is None:
		raise RuntimeError(f"no file found for stem {stem!r}")
	return path


def _file_for_stem(stem: str) -> Path | None:
	matches = [
		line for line in py_lib_py_module.listed_paths(f"{stem}.*")
		if Path(line).stem == stem
	]
	if not matches:
		return None
	if len(matches) > 1:
		raise RuntimeError(
			f"multiple file paths for stem {stem!r} (stem collision?): {matches}"
		)
	return py_bootstrap.GROVE_FOLDER_ROOT / matches[0]


def _concept_files() -> Iterator[tuple[str, str]]:
	paths = frozenset(py_lib_py_module.listed_paths())
	try:
		grove_name = grove_promise_facet(paths=paths).stem
	except ValueError:
		# A missing application must not hide the `@Cultivar`s.
		grove_name = None
	for path in paths:
		if path.startswith((py_bootstrap.CULTIVAR_INSTANCES + "/", py_lib_py_module.ARTIFACTS_COLLECTOR + "/")):
			parent, filename = path.rsplit("/", 2)[-2:]
			yield parent, filename
		elif grove_name and "/" not in path and path.endswith(GROVE_FACET_EXTENSIONS):
			yield grove_name, path


@lru_cache(maxsize=1)
def _promise_facet_stems() -> frozenset[str]:
	return frozenset(
		name for name, filename in _concept_files()
		if filename == f"{name}{mdai_file_py_module.MDAI_SUFFIX}"
	)


@lru_cache(maxsize=1)
def _programmatic_stem_index() -> tuple[tuple[str, str], ...]:
	# Each `@Promise Facet` and each `@Facet` beside one only, so a tool-fixed `@Asset` like aic.svg
	# cannot collide with a `@Promise Facet` stem like AIC.
	index: dict[str, str] = {}

	def _add(stem: str) -> None:
		key = py_lib_py_module.identifier_from_concept(stem)
		prior = index.get(key)
		if prior is not None and prior != stem:
			raise RuntimeError(
				f"programmatic stem collision for {key!r}: {prior!r} vs {stem!r}"
			)
		index[key] = stem

	for parent, filename in _concept_files():
		stem = Path(filename).stem
		if filename == f"{parent}{mdai_file_py_module.MDAI_SUFFIX}":
			_add(stem)
			continue
		for suf in _facet_suffixes_by_length():
			if stem.endswith(suf) and stem[: -len(suf)] == parent:
				_add(stem)
				break
	return tuple(sorted(index.items()))


def forget_ecosystem() -> None:
	# Each of these is read off the paths of the `@Cultivar - Ecosystem` once per process, so a
	# move leaves it describing the tree as it was.
	for cached in (
		_concept_folders_by_name,
		_concept_graph,
		facet_chains,
		_facet_suffixes_by_length,
		_facet_display_by_programmatic,
		_promise_facet_stems,
		_programmatic_stem_index,
	):
		cached.cache_clear()


def _strip_file_suffix(token: str) -> str:
	lower = token.lower()
	for suffix in _FILE_NAME_SUFFIXES:
		if lower.endswith(suffix):
			return token[: -len(suffix)]
	return token


def _normalize_parse_token(value: str | Path) -> str:
	if isinstance(value, Path):
		token = value.as_posix()
	else:
		token = str(value).strip()
	if token.startswith("`") and token.endswith("`") and len(token) >= 2:
		token = token[1:-1].strip()
	if token.startswith("@"):
		token = token[1:].strip()
	token, _mdai_heading = concept_reference_py_module.split_stem_mdai_heading(token)
	# Path / folder forms keep separators for the branch of the code that takes
	# a path; bare file names drop a known extension so stem lookup can run.
	if "/" not in token and "\\" not in token:
		token = _strip_file_suffix(token)
	return token


def _facet_display_name(facet_token: str) -> str:
	token = _normalize_parse_token(facet_token)
	if not token:
		raise RuntimeError("the `facet` argument is empty")
	programmatic = py_lib_py_module.identifier_from_concept(token)
	if programmatic == _DEFAULT_FACET_SLUG:
		return _DEFAULT_FACET
	if programmatic in _facet_display_by_programmatic():
		return _facet_display_by_programmatic()[programmatic]
	# Display form already ("Py Module"), or a path or `@Concept Reference` to the `@Promise Facet` of the `@Facet`.
	if f" {token}" in facet_chains():
		return token
	try:
		resolved = path_to_file(token)
	except RuntimeError as exc:
		raise RuntimeError(f"unknown `@Facet` {facet_token!r}") from exc
	stem = resolved.stem
	if stem == resolved.parent.name:
		if f" {stem}" in facet_chains() or stem in (_DEFAULT_FACET, "Asset"):
			return stem
	raise RuntimeError(f"unknown `@Facet` {facet_token!r}")


def _identity_from_stem(
	stem: str,
	*,
	explicit_facet: str | None,
) -> tuple[str, str, Path]:
	if explicit_facet is not None:
		facet = _facet_display_name(explicit_facet)
		# Resolve the owner before substituting a `@Facet`. A compound stem can
		# be the name of a different `@Concept` with a folder of its own.
		if stem in _promise_facet_stems():
			name = stem
		else:
			try:
				name = _identity_from_stem(stem, explicit_facet=None)[0]
			except RuntimeError:
				# The requested file may be the only stem in the listing.
				# Look it up by its full name so a missing file is named too.
				name = stem
		file_stem = name if facet == _DEFAULT_FACET else f"{name} {facet}"
		path = path_to_file(file_stem)
		owner = _folder_name(path.parent)
		if owner != name:
			raise RuntimeError(f"{path.name!r} belongs to {owner!r}, expected {name!r}")
		return name, facet, path

	# Try another spelling only when the exact stem is absent. A collision
	# already tells the caller which paths need attention.
	path = _file_for_stem(stem)

	if path is not None:
		parent_name = _folder_name(path.parent)
		if path.stem == parent_name:
			return path.stem, _DEFAULT_FACET, path
		matching = [
			suf for suf in _facet_suffixes_by_length() if path.stem.endswith(suf)
		]
		if matching:
			# Parent-folder rule when the file sits in a `@Concept - Folder`.
			promise_facet_stems = _promise_facet_stems()
			viable: list[tuple[str, str]] = []
			for suf in matching:
				prefix = path.stem[: -len(suf)]
				facet = suf.lstrip(" ")
				if prefix == parent_name or prefix in promise_facet_stems:
					viable.append((prefix, facet))
			# De-dupe while preserving longest-first order.
			seen: set[tuple[str, str]] = set()
			unique: list[tuple[str, str]] = []
			for item in viable:
				if item not in seen:
					seen.add(item)
					unique.append(item)
			if len(unique) == 1:
				name, facet = unique[0]
				return name, facet, path
			if len(unique) > 1:
				options = ", ".join(
					f"{name!r} + {facet!r}" for name, facet in unique
				)
				raise RuntimeError(
					f"ambiguous `@Facet` split for stem {stem!r}: {options}"
				)
		# A listed file that is not `@Promise Facet`-shaped and not a co-located `@Facet`
		# (e.g. an `@Asset`) is not a `@Concept` identity — fall through.

	# Programmatic reverse via known-stem index.
	index = dict(_programmatic_stem_index())
	mapped = index.get(stem)
	if mapped is not None:
		return _identity_from_stem(mapped, explicit_facet=None)

	# Display string with a `@Facet` suffix but no exact compound file yet —
	# split against vocabulary and resolve the compound stem.
	matching_suffixes = [
		suf for suf in _facet_suffixes_by_length() if stem.endswith(suf)
	]
	if matching_suffixes:
		promise_facet_stems = _promise_facet_stems()
		viable = []
		for suf in matching_suffixes:
			prefix = stem[: -len(suf)]
			facet = suf.lstrip(" ")
			if prefix in promise_facet_stems:
				file_stem = prefix if facet == _DEFAULT_FACET else f"{prefix} {facet}"
				if _file_for_stem(file_stem) is not None:
					viable.append((prefix, facet))
		seen = set()
		unique = []
		for item in viable:
			if item not in seen:
				seen.add(item)
				unique.append(item)
		if len(unique) == 1:
			name, facet = unique[0]
			file_stem = name if facet == _DEFAULT_FACET else f"{name} {facet}"
			return name, facet, path_to_file(file_stem)
		if len(unique) > 1:
			options = ", ".join(
				f"{name!r} + {facet!r}" for name, facet in unique
			)
			raise RuntimeError(
				f"ambiguous `@Facet` split for stem {stem!r}: {options}"
			)

	raise RuntimeError(f"no `@Concept` found for {stem!r}")


def _identity_from_existing_path(
	abs_path: Path,
	*,
	explicit_facet: str | None,
) -> tuple[str, str, Path] | None:
	if not abs_path.is_file():
		return None
	stem = abs_path.stem
	parent_name = _folder_name(abs_path.parent)
	if explicit_facet is not None:
		facet = _facet_display_name(explicit_facet)
		in_folder = stem == parent_name or stem.startswith(parent_name + " ")
		name = parent_name if in_folder else stem
		file_stem = name if facet == _DEFAULT_FACET else f"{name} {facet}"
		# The file given is that of the `@Facet` asked for: no lookup needed.
		if stem == file_stem:
			return name, facet, abs_path
		# Otherwise it is a sibling of that `@Facet`, which has its own path.
		return _identity_from_stem(name, explicit_facet=explicit_facet)
	if stem == parent_name:
		return stem, _DEFAULT_FACET, abs_path
	matching = [
		suf for suf in _facet_suffixes_by_length() if stem.endswith(suf)
	]
	if not matching:
		return None
	viable: list[tuple[str, str]] = []
	for suf in matching:
		prefix = stem[: -len(suf)]
		facet = suf.lstrip(" ")
		if prefix == parent_name:
			viable.append((prefix, facet))
	seen: set[tuple[str, str]] = set()
	unique: list[tuple[str, str]] = []
	for item in viable:
		if item not in seen:
			seen.add(item)
			unique.append(item)
	if len(unique) == 1:
		name, facet = unique[0]
		return name, facet, abs_path
	if len(unique) > 1:
		options = ", ".join(f"{name!r} + {facet!r}" for name, facet in unique)
		raise RuntimeError(
			f"ambiguous `@Facet` split for stem {stem!r}: {options}"
		)
	return None


def _parse_path_token(
	token: str,
	*,
	explicit_facet: str | None,
) -> tuple[str, str, Path]:
	raw = Path(token)
	abs_path = raw if raw.is_absolute() else (py_bootstrap.GROVE_FOLDER_ROOT / raw)
	# On-disk file: identity from the path itself.
	existing = _identity_from_existing_path(
		abs_path, explicit_facet=explicit_facet
	)
	if existing is not None:
		return existing

	# `@Concept - Folder` → `@Promise Facet` (or explicit `@Facet` sibling).
	if abs_path.is_dir() or token.endswith("/") or token.endswith("\\"):
		name = _folder_name(abs_path)
		promise_facet = abs_path / f"{name}{mdai_file_py_module.MDAI_SUFFIX}"
		if abs_path.is_dir() and promise_facet.is_file() and explicit_facet is None:
			return name, _DEFAULT_FACET, promise_facet
		if explicit_facet is not None:
			return _identity_from_stem(
				name, explicit_facet=explicit_facet
			)
		return _identity_from_stem(
			name, explicit_facet=_DEFAULT_FACET
		)

	stem = _strip_file_suffix(abs_path.name)
	# When the caller gave a path that isn't on disk yet, fall through to
	# resolution by stem.
	if explicit_facet is not None:
		parent_name = _folder_name(abs_path.parent)
		if stem == parent_name or stem.startswith(parent_name + " "):
			return _identity_from_stem(
				parent_name, explicit_facet=explicit_facet
			)
		return _identity_from_stem(
			stem, explicit_facet=explicit_facet
		)
	return _identity_from_stem(stem, explicit_facet=None)


def validate_concept_target(old_abs: Path) -> str | None:
	if not old_abs.exists():
		return f"target not found: {old_abs}"
	target = old_abs.resolve()
	if target == py_bootstrap.GROVE_FOLDER_ROOT:
		return f"rename the application via `@Rename a Grove`: {old_abs}"
	cultivar_root = cultivar_py_module.find_cultivar_root(target)
	if cultivar_root is None:
		collector = py_bootstrap.GROVE_FOLDER_ROOT / py_lib_py_module.ARTIFACTS_COLLECTOR
		if collector not in target.parents:
			return f"target must be inside a `@Cultivar` or the application's `{collector.name}/`: {old_abs}"
	elif target == cultivar_root.resolve():
		return f"rename the `@Cultivar` via `@Rename a Cultivar`: {old_abs}"
	if old_abs.is_dir():
		promise_facet = old_abs / f"{old_abs.name}.mdai"
		if not promise_facet.is_file():
			return (
				"target folder carries no <name>/<name>.mdai `@Promise Facet`, "
				f"so it is no `@Concept - Folder`: {old_abs}"
			)
		return None
	# A rename takes the `@Concept - Folder` and never a file. A file sitting
	# bare in a `@Collector` has no folder; any other belongs to the `@Concept - Folder`
	# it sits in, as its `@Promise Facet` or another `@Facet`.
	if old_abs.parent.name in cultivar_py_module.COLLECTOR_NAMES:
		return (
			"target file sits bare in a `@Collector`, in no `@Concept - Folder` "
			f"-- each `@Concept` has a `@Concept - Folder`, as <name>/<name>.mdai: {old_abs}"
		)
	return (
		"target file belongs to the `@Concept - Folder` it sits in "
		f"-- rename that folder: {old_abs}"
	)


def iter_subtree_concepts(concept_folder: Path) -> Iterator[Path]:
	for collector in sorted(concept_folder.iterdir()):
		if not collector.is_dir() or collector.name not in cultivar_py_module.COLLECTOR_NAMES:
			continue
		for entry in sorted(collector.iterdir()):
			if entry.is_dir():
				yield entry
				yield from iter_subtree_concepts(entry)


def compute_body_renames(mapping: dict[str, str]) -> dict[str, str]:
	renames: dict[str, str] = {}
	for old_rel, new_rel in mapping.items():
		old = Path(old_rel)
		new = Path(new_rel)
		if (
			old.suffix not in _CONCEPT_RENAME_SUFFIXES
			or new.suffix not in _CONCEPT_RENAME_SUFFIXES
		):
			continue
		if old.stem == new.stem:
			continue
		if old.name.startswith("_"):
			continue
		renames[old.stem] = new.stem
	return renames


def _rewrite_h1_text(text: str, *, old_stem: str, new_stem: str) -> tuple[str, bool]:
	# Only the first non-blank line is the H1 candidate, matched whole
	# against "# <old_stem>".
	lines = text.split("\n")
	target = f"# {old_stem}"
	for i, line in enumerate(lines):
		if line.strip() == "":
			continue
		if line.rstrip() == target:
			lines[i] = f"# {new_stem}"
			return ("\n".join(lines), True)
		return (text, False)
	return (text, False)


def body_rename(
	text: str,
	*,
	renames: dict[str, str],
	h1_old_stem: str | None = None,
	h1_new_stem: str | None = None,
) -> tuple[str, int, bool]:
	new_text, concept_reference_count = concept_reference_py_module.rewrite_concept_references(
		text, renames=renames
	)

	h1_rewritten = False
	if h1_old_stem is not None and h1_new_stem is not None:
		new_text, h1_rewritten = _rewrite_h1_text(
			new_text, old_stem=h1_old_stem, new_stem=h1_new_stem
		)

	return new_text, concept_reference_count, h1_rewritten


def compute_programmatic_renames(mapping: dict[str, str]) -> dict[str, str]:
	renames: dict[str, str] = {}
	for old_rel, new_rel in mapping.items():
		old = Path(old_rel)
		new = Path(new_rel)
		if old.suffix not in _PROGRAMMATIC_NAME_SUFFIXES or new.suffix != old.suffix:
			continue
		# A stem that holds a space is that of a `@Facet`. A plain file is
		# reached by where it sits, and no `@Concept - Programmatic Name` is written for it.
		if " " not in old.stem or " " not in new.stem:
			continue
		old_name = py_lib_py_module.identifier_from_concept(old.stem)
		new_name = py_lib_py_module.identifier_from_concept(new.stem)
		if old_name != new_name:
			renames[old_name] = new_name
	return renames


def programmatic_rename(text: str, *, renames: dict[str, str]) -> tuple[str, int]:
	if not renames:
		return text, 0
	# A name is matched whole, so a longer name that holds one is left.
	pattern = re.compile(r"\b(?:" + "|".join(re.escape(old) for old in renames) + r")\b")
	return pattern.subn(lambda match: renames[match.group(0)], text)

import cultivar_py_module

_INSTANCES_COLLECTOR = "Instances"

# The folder of a `@Concept Shell` is
# .../Codex/Instances/<Codex>/Subconcepts/Concept Shell/Instances/<Name>.
_SHELL_COLLECTOR = ("Subconcepts", "Concept Shell", _INSTANCES_COLLECTOR)
_CODEX_INSTANCES = ("Codex", _INSTANCES_COLLECTOR)




def is_concept_shell(folder: tuple[str, ...]) -> bool:
	return folder[-4:-1] == _SHELL_COLLECTOR


def promise_facet_path(folder: tuple[str, ...]) -> str:
	return "/".join((*folder, f"{folder[-1]}.mdai"))


def nearest_promise_facet_path(
	folder: tuple[str, ...],
	*,
	concept_folders: set[tuple[str, ...]] | frozenset[tuple[str, ...]],
) -> list[str]:
	# A folder with no `@Promise Facet` holds nothing a problem can be shown on,
	# so the problem is shown on the nearest folder that has one.
	for end in range(len(folder), 0, -1):
		if folder[:end] in concept_folders:
			return [promise_facet_path(folder[:end])]
	return []


def concept_shell_problems(*, paths: frozenset[str] | None = None) -> tuple[dict, ...]:
	folders: set[tuple[str, ...]] = set()
	concept_folders_by_name: dict[str, set[tuple[str, ...]]] = {}
	for line in sorted(paths) if paths is not None else cultivar_py_module.ecosystem_paths():
		parts = tuple(line.split("/"))
		folders.update(parts[:i] for i in range(2, len(parts)))
		if len(parts) >= 2 and parts[-1] == f"{parts[-2]}.mdai":
			concept_folders_by_name.setdefault(parts[-2], set()).add(parts[:-1])
	all_concept_folders = {
		each for found in concept_folders_by_name.values() for each in found
	}

	problems: list[dict] = []
	for folder in sorted(folders):
		if folder[-2] != _INSTANCES_COLLECTOR:
			continue
		name = folder[-1]
		listed = "/".join(folder)
		concept_folders = concept_folders_by_name.get(name, set())
		nearest = nearest_promise_facet_path(folder, concept_folders=all_concept_folders)
		if not is_concept_shell(folder):
			if folder not in concept_folders:
				problems.append({
					"sentence": (
						f"{listed} has no `{name}.mdai`; a folder under "
						"Instances/ is an `@Instance` carrying its `@Promise Facet`, or a "
						"`@Concept Shell` under Concept Shell/Instances/ in a `@Codex`"
					),
					"paths": nearest,
				})
			continue
		if folder[-7:-5] != _CODEX_INSTANCES:
			problems.append({
				"sentence": (
					f"{listed} is a `@Concept Shell` outside an `@Instance` of `@Codex`; "
					"Concept Shell/Instances/ sits directly in one"
				),
				"paths": nearest,
			})
			continue
		if folder in concept_folders:
			problems.append({
				"sentence": (
					f"{listed} carries `{name}.mdai`; a `@Concept Shell` has no `@Promise Facet`"
				),
				"paths": [promise_facet_path(folder)],
			})
			continue
		codex = folder[:-4]
		if len(concept_folders) != 1 or next(iter(concept_folders))[:len(codex)] == codex:
			found = ", ".join(sorted("/".join(f) for f in concept_folders)) or "none"
			problems.append({
				"sentence": (
					f"{listed} must resolve to exactly one `{name}/{name}.mdai` "
					f"in another Codex; found: {found}"
				),
				"paths": sorted(promise_facet_path(f) for f in concept_folders) or nearest,
			})
	return tuple(problems)

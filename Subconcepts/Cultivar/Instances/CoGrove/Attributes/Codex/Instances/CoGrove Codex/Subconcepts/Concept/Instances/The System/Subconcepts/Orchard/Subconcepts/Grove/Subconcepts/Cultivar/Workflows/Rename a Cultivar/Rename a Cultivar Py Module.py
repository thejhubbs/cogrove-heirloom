import cultivar_py_module
import py_lib_py_module
import rename_a_concept_py_module
import sync_probe_caches_py_module


def rename(*, old_name: str, new_name: str) -> dict:
	rename_a_concept_py_module.validate_new_name(new_name)
	try:
		cultivar_root = cultivar_py_module.resolve_cultivar(old_name)
	except RuntimeError as exc:
		raise ValueError(str(exc)) from exc
	# The folder is the last move, so a name already taken would be refused
	# only once every move before it had been committed.
	if new_name in {peer.name for peer in cultivar_py_module.iter_peer_cultivars()}:
		raise ValueError(f"a `@Cultivar` is already named {new_name!r}")

	result = rename_a_concept_py_module.execute_rename(
		{
			"old_path": py_lib_py_module.grove_path(cultivar_root),
			"new_name": new_name,
			"recursive": True,
			"operations": rename_a_concept_py_module.enumerate_recursive_operations(
				cultivar_root, new_name=new_name
			),
		}
	)
	# A `@Probe Cache` output holds each path as it was read before the
	# rename, and a name reaches its file through one.
	sync_probe_caches_py_module.generate_all()
	return {
		"old_name": old_name,
		**result,
		"next_step": "run `@Quality Gate`",
	}

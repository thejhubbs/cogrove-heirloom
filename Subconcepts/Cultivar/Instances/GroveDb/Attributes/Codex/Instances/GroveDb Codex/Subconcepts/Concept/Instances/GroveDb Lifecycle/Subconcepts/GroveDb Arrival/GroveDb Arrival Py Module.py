import install_what_arrived_py_module
import grovedb_lifecycle_py_module
import grovedb_migrate_py_module


_NAME = "grovedb"
_COMMAND_LINE = "pycli grovedb_migrate_py_script"


def install() -> list[dict]:
	# A new database differs from nothing: its first connection migrates it.
	ahead = {} if grovedb_lifecycle_py_module.is_new() else grovedb_migrate_py_module.preview()
	if not ahead.get("database_tables"):
		return [_step(install_what_arrived_py_module.NOT_NEEDED)]
	judged = _needs_judging(ahead)
	if judged:
		return [_step(install_what_arrived_py_module.HELD, reason=f"{judged}. `@Sync GroveDb Schema` says what to do first")]
	migrated = grovedb_migrate_py_module.migrate()
	return [_step(install_what_arrived_py_module.DONE, database_tables=sorted(ahead["database_tables"]), snapshot=migrated["snapshot"])]


def _needs_judging(ahead: dict) -> str:
	# A migration keeps every row. These two lose something, or look as if they had.
	renamed = [f"`{one['database_table']}` looks like `{one['renamed_from']}` renamed" for one in ahead["possible_renames"]]
	dropped = [
		f"`{database_table}` would lose the values of {', '.join(plan['dropped'])}"
		for database_table, plan in ahead["database_tables"].items()
		if plan["dropped"]
	]
	return "; ".join([*renamed, *dropped])


def _step(state: str, **extra: object) -> dict:
	return install_what_arrived_py_module.step(_NAME, command_line=_COMMAND_LINE, state=state, **extra)

from pathlib import Path

import py_bootstrap

import artifact_history_py_module
import daysteward_event_py_module
import daysteward_registerbook_source_py_module
import daysteward_reminder_py_module
import grovedb_delete_py_module
import localdb_get_list_py_module

_ARTIFACTS = "Artifacts"


def _root() -> Path:
	return py_bootstrap.GROVE_FOLDER_ROOT


@artifact_history_py_module.one_snapshot()
def delete_source(source: str) -> dict:
	record = daysteward_registerbook_source_py_module.record(source)
	name = record["name"]
	folder = (_root() / record["path"]).parent
	# Only the folder of the `@Artifact`, its own under the collector of its kind, is removed.
	if folder.name != name or folder.parent.name != _ARTIFACTS:
		raise ValueError(
			f"The `@Artifact` of {name} is not in a `@Concept - Folder` under `{_ARTIFACTS}/`, so it is left as it is."
		)
	daysteward_registerbook_source_py_module.check_write(record)
	snapshot = artifact_history_py_module.snapshot()
	relative = folder.relative_to(_root()).as_posix()
	artifact_history_py_module.check_clean([relative])
	files = [rel for rel in snapshot.paths() if rel.startswith(relative + "/")]
	events = localdb_get_list_py_module.get_list(
		database_table=daysteward_event_py_module.DATABASE_TABLE, filter={"source": name}, limit=0
	)
	reminders = 0
	for event in events:
		reminders += daysteward_reminder_py_module.remove_unfired(event["key"])
		grovedb_delete_py_module.delete(database_table=daysteward_event_py_module.DATABASE_TABLE, id=event["id"])
	# The `@Artifact` goes last, so a failure before it leaves a source that can be dropped again.
	artifact_history_py_module.save_changes(
		{rel: None for rel in files}, message="Remove a DaySteward source", expected=snapshot
	)
	# Empty folders only. A new draft in the meantime stays in place.
	for path in sorted({(_root() / rel).parent for rel in files}, reverse=True):
		while path.is_relative_to(folder) and path.is_dir() and not any(path.iterdir()):
			path.rmdir()
			path = path.parent
	return {"source": name, "events": len(events), "reminders": reminders, "record": record["path"]}

import shutil
from pathlib import Path

import py_bootstrap

import daysteward_event_py_module
import daysteward_registerbook_source_py_module
import daysteward_reminder_py_module
import localdb_delete_py_module
import localdb_get_list_py_module

_ARTIFACTS = "Artifacts"


def _root() -> Path:
	return py_bootstrap.GROVE_FOLDER_ROOT


def delete_source(source: str) -> dict:
	record = daysteward_registerbook_source_py_module.record(source)
	name = record["name"]
	folder = (_root() / record["path"]).parent
	# Only the folder of the `@Artifact`, its own under the collector of its kind, is removed.
	if folder.name != name or folder.parent.name != _ARTIFACTS:
		raise ValueError(
			f"The `@Artifact` of {name} is not in a `@Concept - Folder` under `{_ARTIFACTS}/`, so it is left as it is."
		)
	events = localdb_get_list_py_module.get_list(
		database_table=daysteward_event_py_module.DATABASE_TABLE, filter={"source": name}, limit=0
	)
	reminders = 0
	for event in events:
		reminders += daysteward_reminder_py_module.remove_unfired(event["key"])
		localdb_delete_py_module.delete(database_table=daysteward_event_py_module.DATABASE_TABLE, id=event["id"])
	# The `@Artifact` goes last, so a failure before it leaves a source that can be dropped again.
	shutil.rmtree(folder)
	return {"source": name, "events": len(events), "reminders": reminders, "record": record["path"]}

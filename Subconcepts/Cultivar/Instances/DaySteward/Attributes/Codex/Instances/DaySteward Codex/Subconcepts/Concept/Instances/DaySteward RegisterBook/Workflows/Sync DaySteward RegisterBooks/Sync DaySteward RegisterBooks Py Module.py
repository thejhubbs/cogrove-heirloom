import artifact_history_py_module
import daysteward_alert_py_module
import daysteward_registerbook_source_py_module
import dispatch_an_agent_py_module
import py_lib_py_module
from mdai_file_py_module import MdaiError

CONCEPT = "Sync DaySteward RegisterBooks"
TIER = "Assistant"
# Under the hour a tick gives a job, so a sync that runs long ends as a failed
# dispatch, which still alerts, and not as a job the tick stopped.
TIMEOUT_SECONDS = 50 * 60
_WHY_LIMIT = 200
_NO_SOURCE = "No source is set up, so there is nothing to sync."


@artifact_history_py_module.one_snapshot()
def sources() -> list[dict]:
	listed: list[dict] = []
	for record in daysteward_registerbook_source_py_module.records():
		try:
			fed = daysteward_registerbook_source_py_module.registerbook(record)
			state = daysteward_registerbook_source_py_module.sync_state(record)
		except (MdaiError, OSError, ValueError):
			# A source whose `@Artifact` cannot be read still lists, so the rest are synced.
			fed, state = None, None
		listed.append({**record, "registerbook": fed, "sync_state": state})
	return listed


def _failed(why: str) -> dict:
	line = " ".join(why.split())[:_WHY_LIMIT] or "The dispatch gave no reason."
	shown = daysteward_alert_py_module.fire_alert(
		{
			"title": "The sync did not finish",
			"body": f"{line} Ask for a RegisterBook sync to retry.",
			"opens": {"chat": f"`@{CONCEPT} Skill`"},
		}
	)
	return {"dispatched": True, "ok": False, "why": line, "alert": shown}


@artifact_history_py_module.one_snapshot()
def sync_all() -> dict:
	if py_lib_py_module.is_work_grove():
		raise ValueError("Run the sync in the `@Grove - Primary`.")
	if not daysteward_registerbook_source_py_module.records():
		return {"dispatched": False, "ok": True, "why": _NO_SOURCE}
	try:
		reply = dispatch_an_agent_py_module.dispatch_an_agent(
			concept=CONCEPT, arguments={}, tier=TIER, timeout=TIMEOUT_SECONDS
		)
	except (RuntimeError, ValueError) as exc:
		return _failed(str(exc))
	if not reply["ok"]:
		why = reply["stderr"] or reply["text"] or f"The `@Agent` ended with exit code {reply['exit_code']}."
		return _failed(why)
	return {"dispatched": True, "ok": True, "text": reply["text"]}

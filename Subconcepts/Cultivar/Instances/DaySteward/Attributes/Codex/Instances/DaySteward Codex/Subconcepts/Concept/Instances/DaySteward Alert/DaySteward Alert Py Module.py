from pathlib import Path

import py_bootstrap

import coding_agent_harness_py_module
import coding_agent_harness_ide_extension_py_module as harness_extension
import operating_system_notification_py_module
import user_profile_py_module

_ALERT_KEYS = ("title", "body", "opens")
_LINK_KINDS = ("chat",)
_A_LINK = '`{"chat": <prompt>}`'


def _named(names: tuple[str, ...] | list[str]) -> str:
	return ", ".join(f"`{name}`" for name in names)


def _checked_text(value: object, *, what: str) -> str:
	if not isinstance(value, str) or not value.strip():
		raise ValueError(f"{what} takes text, got {value!r}.")
	return value.strip()


def _checked_link(link: object, *, what: str) -> dict:
	if not isinstance(link, dict) or len(link) != 1 or next(iter(link)) not in _LINK_KINDS:
		raise ValueError(f"{what} takes one link, {_A_LINK}, got {link!r}.")
	kind, value = next(iter(link.items()))
	if not isinstance(value, str) or not value.strip():
		raise ValueError(f"{what} takes one link, {_A_LINK}, got {link!r}.")
	return {kind: value.strip()}


def checked_alert(alert: dict) -> dict:
	if not isinstance(alert, dict):
		raise ValueError(
			f"An alert comes as an object of {_named(_ALERT_KEYS)}, not a {type(alert).__name__}."
		)
	unknown = sorted(set(alert) - set(_ALERT_KEYS))
	if unknown:
		raise ValueError(f"An alert holds {_named(_ALERT_KEYS)}, not {_named(unknown)}.")
	if alert.get("title") is None:
		raise ValueError("An alert needs a `title`.")
	body = alert.get("body")
	if body is not None and not isinstance(body, str):
		raise ValueError(f"`body` takes text, got {body!r}.")
	opens = alert.get("opens")
	return {
		"title": _checked_text(alert["title"], what="`title`"),
		"body": (body.strip() or None) if body is not None else None,
		"opens": _checked_link(opens, what="`opens`") if opens is not None else None,
	}


def _root() -> Path:
	return py_bootstrap.GROVE_FOLDER_ROOT


def _link_url(link: dict | None, *, preference: str | None) -> str | None:
	if link is None:
		return None
	try:
		if user_profile_py_module.works_in_ide():
			return harness_extension.ide_chat_link(link["chat"], preference=preference)
		return coding_agent_harness_py_module.terminal_chat_link(link["chat"], preference=preference)
	except coding_agent_harness_py_module.CodingAgentHarnessError:
		# A missing preference must not silence the alert, even about setup itself.
		return None


def fire_alert(alert: dict, *, preference: str | None = None) -> dict:
	alert = checked_alert(alert)
	return operating_system_notification_py_module.show_notification(
		{
			"title": alert["title"], "body": alert["body"],
			"opens": _link_url(alert["opens"], preference=preference),
		},
		# The name of a `@Grove` is its folder's name.
		app_name=_root().name,
	)

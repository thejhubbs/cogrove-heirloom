import urllib.parse
from pathlib import Path

import py_bootstrap

import coding_agent_harness_py_module
import operating_system_notification_py_module
import user_profile_py_module

_ALERT_KEYS = ("title", "body", "opens", "buttons")
_BUTTON_KEYS = ("label", "opens")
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


def _checked_button(button: object) -> dict:
	if not isinstance(button, dict) or sorted(button) != sorted(_BUTTON_KEYS):
		raise ValueError(f"Each button holds {_named(_BUTTON_KEYS)}, got {button!r}.")
	return {
		"label": _checked_text(button["label"], what="A button's `label`"),
		"opens": _checked_link(button["opens"], what="A button's `opens`"),
	}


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
	buttons = alert.get("buttons")
	if buttons is None:
		buttons = []
	if not isinstance(buttons, list):
		raise ValueError(f"`buttons` takes a list, each of {_named(_BUTTON_KEYS)}.")
	if len(buttons) > operating_system_notification_py_module.BUTTON_LIMIT:
		raise ValueError(f"An alert holds at most {operating_system_notification_py_module.BUTTON_LIMIT} buttons, got {len(buttons)}.")
	opens = alert.get("opens")
	return {
		"title": _checked_text(alert["title"], what="`title`"),
		"body": (body.strip() or None) if body is not None else None,
		"opens": _checked_link(opens, what="`opens`") if opens is not None else None,
		"buttons": [_checked_button(button) for button in buttons],
	}


def _root() -> Path:
	return py_bootstrap.GROVE_FOLDER_ROOT


def _ai_chat_link_url(prompt: str, *, template: str) -> str:
	filled = {
		"<grove>": urllib.parse.quote(str(_root()), safe=""),
		"<prompt>": urllib.parse.quote(prompt, safe=""),
	}
	for slot, value in filled.items():
		template = template.replace(slot, value)
	return template


def _linked(alert: dict) -> tuple[str | None, list[dict]]:
	# `@AI Chat` opens in the `@IDE` where `@The User` works in it, and in a terminal otherwise.
	kind = "ide" if user_profile_py_module.works_in_ide() else "terminal"
	template = coding_agent_harness_py_module.ai_chat_links()[kind]

	def _url(link: dict | None) -> str | None:
		if link is None:
			return None
		return _ai_chat_link_url(link["chat"], template=template)

	opens = _url(alert["opens"])
	buttons = [{"label": button["label"], "opens": _url(button["opens"])} for button in alert["buttons"]]
	return opens, buttons


def fire_alert(alert: dict) -> dict:
	alert = checked_alert(alert)
	opens, buttons = _linked(alert)
	return operating_system_notification_py_module.show_notification(
		{"title": alert["title"], "body": alert["body"], "opens": opens, "buttons": buttons},
		# The name of a `@Grove` is its folder's name.
		app_name=_root().name,
	)

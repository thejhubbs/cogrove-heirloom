from pathlib import Path


def _unescape(body: str) -> str:
	chars: list[str] = []
	index = 0
	while index < len(body):
		if body[index] == "\\" and index + 1 < len(body):
			chars.append(body[index + 1])
			index += 2
			continue
		chars.append(body[index])
		index += 1
	return "".join(chars)


def _unquote(raw: str) -> str:
	if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "\"'":
		body = raw[1:-1]
		if raw[0] == "'":
			return body
		return _unescape(body)
	return raw


def _parse(text: str) -> dict[str, str]:
	values: dict[str, str] = {}
	for line in text.splitlines():
		stripped = line.strip()
		if not stripped or stripped.startswith("#"):
			continue
		if stripped.startswith("export "):
			stripped = stripped[len("export "):].strip()
		if "=" not in stripped:
			continue
		key, _, raw = stripped.partition("=")
		key = key.strip()
		if key:
			values[key] = _unquote(raw.strip())
	return values


def read_env(path: Path) -> dict[str, str]:
	if not path.is_file():
		return {}
	return _parse(path.read_text(encoding="utf-8"))

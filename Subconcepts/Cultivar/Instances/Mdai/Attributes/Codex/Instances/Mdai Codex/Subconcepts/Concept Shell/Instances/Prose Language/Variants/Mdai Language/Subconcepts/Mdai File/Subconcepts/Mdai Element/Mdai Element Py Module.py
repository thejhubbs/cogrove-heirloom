from dataclasses import dataclass

from collections.abc import Sequence

# The fence-aware scanner is the source of truth for each `@Mdai Element`
# and source order, feeding both the concrete lossless stream and every
# friendly semantic view.

_FENCE_CHAR = "`"
_FENCE_MIN_RUN = 3
_MDAI_HEADING_MARKER = "#"

SEPARATOR = "---"
MDAI_HEADING_NODE_MIN_LEVEL = 2
MDAI_HEADING_NODE_MAX_LEVEL = 6


@dataclass(frozen=True)
class ScannedMdaiHeading:
	level: int
	mdai_heading: str
	line_index: int


@dataclass(frozen=True)
class ScannedMdaiSeparator:
	line_index: int


@dataclass(frozen=True)
class ScannedText:
	lines: tuple[str, ...]
	line_index: int


ScannedToken = ScannedMdaiHeading | ScannedMdaiSeparator | ScannedText


def step_fence(line: str, *, open_run: int) -> int:
	# `@Code Fence Standard - Delimiters`. `open_run` is the backtick
	# run of the fence `line` sits in, or 0 outside one. The return is the
	# same for the line after it, so a changed value marks a delimiter.
	run = 0
	while run < len(line) and line[run] == _FENCE_CHAR:
		run += 1
	if open_run == 0:
		return run if run >= _FENCE_MIN_RUN else 0
	if run >= open_run and not line[run:].strip():
		return 0
	return open_run


def is_separator_line(line: str) -> bool:
	# `@Mdai Separator`: the line is `---` from its first character, so an
	# indented one is text.
	return line.rstrip() == SEPARATOR


def scan_mdai_heading_token(line: str) -> tuple[int, str] | None:
	run_length = 0
	while run_length < len(line) and line[run_length] == _MDAI_HEADING_MARKER:
		run_length += 1
	# `@Mdai Heading - Levels`: seven or more `#`s make a line of text.
	if run_length == 0 or run_length > MDAI_HEADING_NODE_MAX_LEVEL:
		return None
	if run_length >= len(line) or line[run_length] != " ":
		return None
	return run_length, line[run_length + 1:]


def introduces_h2(lines: Sequence[str], *, after_index: int) -> bool:
	lookahead = after_index + 1
	if lookahead < len(lines) and lines[lookahead].strip() == "":
		lookahead += 1
	if lookahead >= len(lines):
		return False
	mdai_heading_token = scan_mdai_heading_token(lines[lookahead])
	return mdai_heading_token is not None and mdai_heading_token[0] == MDAI_HEADING_NODE_MIN_LEVEL


def scan_mdai_elements(lines: Sequence[str]) -> tuple[ScannedToken, ...]:
	tokens: list[ScannedToken] = []
	pending: list[str] = []
	pending_start = 0
	open_run = 0

	def flush_pending() -> None:
		if pending:
			tokens.append(ScannedText(lines=tuple(pending), line_index=pending_start))
			pending.clear()

	index = 0
	total = len(lines)
	while index < total:
		line = lines[index]

		after = step_fence(line, open_run=open_run)
		if open_run or after:
			if not pending:
				pending_start = index
			pending.append(line)
			open_run = after
			index += 1
			continue

		mdai_heading_token = scan_mdai_heading_token(line)
		if mdai_heading_token is not None:
			flush_pending()
			level, mdai_heading = mdai_heading_token
			tokens.append(ScannedMdaiHeading(level=level, mdai_heading=mdai_heading, line_index=index))
			index += 1
			continue

		if is_separator_line(line) and introduces_h2(lines, after_index=index):
			flush_pending()
			tokens.append(ScannedMdaiSeparator(line_index=index))
			index += 1
			continue

		if not pending:
			pending_start = index
		pending.append(line)
		index += 1

	flush_pending()
	return tuple(tokens)

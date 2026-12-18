import { isBlank, prepareText, splitLines } from "mdai_file_ts_module";

export const SEPARATOR = "---";
export const MDAI_HEADING_NODE_MIN_LEVEL = 2;
export const MDAI_HEADING_NODE_MAX_LEVEL = 6;
const FENCE_CHAR = "`";
const FENCE_MIN_RUN = 3;

// ---------------------------------------------------------------------------
// Fences
// ---------------------------------------------------------------------------

// `@Code Fence Standard - Delimiters`. `openRun` is the backtick run of
// the fence `line` sits in, or 0 outside one. The return is the same for the
// line after it, so a changed value marks a delimiter.
export function stepFence(line: string, { openRun }: { openRun: number }): number {
	let run = 0;
	while (run < line.length && line[run] === FENCE_CHAR) {
		run++;
	}
	if (openRun === 0) {
		return run >= FENCE_MIN_RUN ? run : 0;
	}
	if (run >= openRun && line.slice(run).trim() === "") {
		return 0;
	}
	return openRun;
}

export function fencedBlockSpans(text: string): Array<[number, number]> {
	const lines = splitLines(text);
	const starts: number[] = [];
	let cursor = 0;
	for (const line of lines) {
		starts.push(cursor);
		cursor += line.length + 1;
	}
	const spans: Array<[number, number]> = [];
	let openRun = 0;
	let openAt = 0;
	for (let index = 0; index < lines.length; index++) {
		const after = stepFence(lines[index], { openRun });
		if (openRun === 0 && after !== 0) {
			openAt = starts[index];
		} else if (openRun !== 0 && after === 0) {
			spans.push([openAt, starts[index] + lines[index].length]);
		}
		openRun = after;
	}
	if (openRun !== 0) {
		spans.push([openAt, prepareText(text).length]);
	}
	return spans;
}

// ---------------------------------------------------------------------------
// Tokens
// ---------------------------------------------------------------------------

// `@Mdai Separator`: the line is `---` from its first character, so an
// indented one is text.
export function isSeparatorLine(line: string): boolean {
	return line.trimEnd() === SEPARATOR;
}

export function scanMdaiHeadingToken(line: string): { level: number; mdaiHeading: string } | null {
	let level = 0;
	while (level < line.length && line[level] === "#") {
		level++;
	}
	// `@Mdai Heading - Levels`: seven or more `#`s make a line of text.
	if (level === 0 || level > MDAI_HEADING_NODE_MAX_LEVEL || level >= line.length || line[level] !== " ") {
		return null;
	}
	return { level, mdaiHeading: line.slice(level + 1) };
}

// A `---` is structural only when the next content line is an H2. One blank
// line may sit between them; a second blank, or any other line, keeps the
// `---` in the `@Mdai Heading - Body`.
export function introducesH2(lines: string[], { afterIndex }: { afterIndex: number }): boolean {
	let lookahead = afterIndex + 1;
	if (lookahead < lines.length && isBlank(lines[lookahead])) {
		lookahead++;
	}
	if (lookahead >= lines.length) {
		return false;
	}
	const mdaiHeadingToken = scanMdaiHeadingToken(lines[lookahead]);
	return mdaiHeadingToken !== null && mdaiHeadingToken.level === MDAI_HEADING_NODE_MIN_LEVEL;
}

export interface ScannedMdaiHeading {
	kind: "mdai-heading";
	level: number;
	mdaiHeading: string;
	lineIndex: number;
}

export interface ScannedMdaiSeparator {
	kind: "mdai-separator";
	lineIndex: number;
}

export interface ScannedText {
	kind: "text";
	lines: string[];
	lineIndex: number;
}

export type ScannedToken = ScannedMdaiHeading | ScannedMdaiSeparator | ScannedText;

export function scanMdaiElements(lines: string[]): ScannedToken[] {
	const tokens: ScannedToken[] = [];
	let pending: string[] = [];
	let pendingStart = 0;
	let openRun = 0;

	function flushPending(): void {
		if (pending.length === 0) {
			return;
		}
		tokens.push({ kind: "text", lines: pending, lineIndex: pendingStart });
		pending = [];
	}

	for (let index = 0; index < lines.length; index++) {
		const line = lines[index];
		const after = stepFence(line, { openRun });
		if (openRun !== 0 || after !== 0) {
			if (pending.length === 0) {
				pendingStart = index;
			}
			pending.push(line);
			openRun = after;
			continue;
		}
		const mdaiHeadingToken = scanMdaiHeadingToken(line);
		if (mdaiHeadingToken !== null) {
			flushPending();
			tokens.push({
				kind: "mdai-heading",
				level: mdaiHeadingToken.level,
				mdaiHeading: mdaiHeadingToken.mdaiHeading,
				lineIndex: index,
			});
			continue;
		}
		if (isSeparatorLine(line) && introducesH2(lines, { afterIndex: index })) {
			flushPending();
			tokens.push({ kind: "mdai-separator", lineIndex: index });
			continue;
		}
		if (pending.length === 0) {
			pendingStart = index;
		}
		pending.push(line);
	}
	flushPending();
	return tokens;
}

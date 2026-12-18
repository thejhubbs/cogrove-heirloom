import { MDAI_HEADING_NODE_MIN_LEVEL, isSeparatorLine, scanMdaiHeadingToken, stepFence } from "mdai_element_ts_module";
import { isBlank, splitLines } from "mdai_file_ts_module";

function splitBlankGroups(lines: string[]): string[][] {
	const groups: string[][] = [];
	let current: string[] = [];
	let openRun = 0;
	for (const line of lines) {
		const after = stepFence(line, { openRun });
		if (openRun !== 0 || after !== 0) {
			current.push(line);
			openRun = after;
			continue;
		}
		if (isBlank(line)) {
			if (current.length > 0) {
				groups.push(current);
				current = [];
			}
			continue;
		}
		current.push(line);
	}
	if (current.length > 0) {
		groups.push(current);
	}
	return groups;
}

// The `@Mdai Preamble` ends at the first top-level `---` or H2–H6 `@Mdai Heading`.
// A fence hides both. When the boundary is an `@Mdai Heading`, that one is `@Mdai Body`.
function scanMdaiPreambleEnd(lines: string[]): number {
	let openRun = 0;
	for (let index = 0; index < lines.length; index++) {
		const line = lines[index];
		const after = stepFence(line, { openRun });
		if (openRun !== 0 || after !== 0) {
			openRun = after;
			continue;
		}
		if (isSeparatorLine(line)) {
			return index;
		}
		const mdaiHeadingToken = scanMdaiHeadingToken(line);
		if (mdaiHeadingToken !== null && mdaiHeadingToken.level >= MDAI_HEADING_NODE_MIN_LEVEL) {
			return index;
		}
	}
	return lines.length;
}

export function liftMdai(text: string): { mdaiFileTitle: string | null; definition: string | null } {
	const lines = splitLines(text);
	let rest = lines.slice(0, scanMdaiPreambleEnd(lines));
	let mdaiFileTitle: string | null = null;
	if (rest.length > 0) {
		const mdaiHeadingToken = scanMdaiHeadingToken(rest[0]);
		if (mdaiHeadingToken !== null && mdaiHeadingToken.level === 1) {
			mdaiFileTitle = mdaiHeadingToken.mdaiHeading;
			rest = rest.slice(1);
		}
	}
	const groups = splitBlankGroups(rest);
	let definition: string | null = null;
	if (groups.length > 0) {
		const candidate = groups[0];
		if (
			candidate.length === 1 &&
			scanMdaiHeadingToken(candidate[0]) === null &&
			!isSeparatorLine(candidate[0])
		) {
			definition = candidate[0];
		}
	}
	return { mdaiFileTitle, definition };
}

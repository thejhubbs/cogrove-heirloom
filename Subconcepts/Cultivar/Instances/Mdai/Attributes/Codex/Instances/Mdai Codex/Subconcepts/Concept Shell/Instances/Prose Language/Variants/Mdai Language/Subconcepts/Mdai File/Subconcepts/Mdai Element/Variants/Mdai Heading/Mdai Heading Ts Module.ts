import * as fs from "fs";
import { unmarkConceptReferences } from "concept_reference_ts_module";
import {
	MDAI_HEADING_NODE_MIN_LEVEL,
	introducesH2,
	isSeparatorLine,
	scanMdaiHeadingToken,
	scanMdaiElements,
	stepFence,
} from "mdai_element_ts_module";
import { isBlank, splitLines } from "mdai_file_ts_module";

export interface MdaiHeadingHit {
	line: number;
	mdaiHeading: string;
}

export interface MdaiHeadingNode {
	level: number; // 2-6
	mdaiHeading: string; // raw text of the `@Mdai Heading`
	normalizedMdaiHeading: string; // its `mdaiHeadingAddress`, lowercased for matching
	line: number; // 0-indexed
	children: MdaiHeadingNode[];
	fenced: MdaiHeadingNode[]; // each top-level `@Mdai Heading` of each `@Mdai Fence` in the `@Mdai Heading - Body - Text` of this one
}

export interface MdaiHeadingPathHit {
	line: number;
	mdaiHeading: string;
	failedSegment?: number; // if path not fully resolved, which segment failed (0-indexed into path)
}

const MDAI_FENCE_TAG = "mdai";

// The `@Mdai Heading` that a `@Concept Reference Standard - Format - Heading Path`
// names, as `@Concept Reference Standard - Resolution` has it.
// Mirrors `normalize_mdai_heading` in `@Mdai File Py Module`, before its case fold.
export function mdaiHeadingAddress(mdaiHeading: string): string {
	return unmarkConceptReferences(mdaiHeading).trim();
}

function normalizeAddress(value: string): string {
	return mdaiHeadingAddress(value).toLowerCase();
}

function normalizeBodyLines(lines: string[]): string[] {
	const normalized: string[] = [];
	let openRun = 0;
	let pendingBlank = false;
	for (const line of lines) {
		const after = stepFence(line, { openRun });
		if (openRun !== 0) {
			normalized.push(line);
			openRun = after;
			continue;
		}
		if (after !== 0) {
			if (normalized.length > 0 && pendingBlank) {
				normalized.push("");
			}
			pendingBlank = false;
			normalized.push(line);
			openRun = after;
			continue;
		}
		if (isBlank(line)) {
			pendingBlank = true;
			continue;
		}
		if (normalized.length > 0 && pendingBlank) {
			normalized.push("");
		}
		pendingBlank = false;
		normalized.push(line);
	}
	return normalized;
}

// ---------------------------------------------------------------------------
// `@Mdai Heading - Body - Text`
// ---------------------------------------------------------------------------

export function extractMdaiHeadingBodyText(
	lines: string[],
	{ mdaiHeadingBodyStart, linesEnd }: { mdaiHeadingBodyStart: number; linesEnd: number },
): string | null {
	const mdaiHeadingBodyText: string[] = [];
	let openRun = 0;
	const end = Math.min(linesEnd, lines.length);
	for (let index = mdaiHeadingBodyStart; index < end; index++) {
		const line = lines[index];
		const after = stepFence(line, { openRun });
		if (openRun !== 0 || after !== 0) {
			mdaiHeadingBodyText.push(line);
			openRun = after;
			continue;
		}
		const mdaiHeadingToken = scanMdaiHeadingToken(line);
		if (mdaiHeadingToken !== null && mdaiHeadingToken.level >= MDAI_HEADING_NODE_MIN_LEVEL) {
			break;
		}
		if (isSeparatorLine(line) && introducesH2(lines, { afterIndex: index })) {
			break;
		}
		mdaiHeadingBodyText.push(line);
	}
	const normalized = normalizeBodyLines(mdaiHeadingBodyText);
	if (normalized.length === 0) {
		return null;
	}
	return normalized.join("\n");
}

// ---------------------------------------------------------------------------
// `@Mdai Heading` tree
// ---------------------------------------------------------------------------

// Each top-level `@Mdai Heading` of each `@Mdai Fence` in one text run, per
// `@Concept Reference Standard - Format - Fenced Mdai Heading`. `lineOffset` is
// the run's first line in the file, so a fenced `@Mdai Heading` keeps its file line.
// A fence that never closes holds nothing.
function fencedMdaiHeadings(
	lines: string[],
	{ lineOffset }: { lineOffset: number },
): MdaiHeadingNode[] {
	const found: MdaiHeadingNode[] = [];
	let openRun = 0;
	let openAt = 0;
	let tagged = false;
	for (let index = 0; index < lines.length; index++) {
		const line = lines[index];
		const after = stepFence(line, { openRun });
		if (openRun === 0 && after !== 0) {
			openAt = index;
			tagged = line.slice(after).trim() === MDAI_FENCE_TAG;
		} else if (openRun !== 0 && after === 0 && tagged) {
			found.push(
				...buildMdaiHeadingTree(lines.slice(openAt + 1, index), {
					lineOffset: lineOffset + openAt + 1,
				}),
			);
		}
		openRun = after;
	}
	return found;
}

function buildMdaiHeadingTree(
	lines: string[],
	{ lineOffset }: { lineOffset: number },
): MdaiHeadingNode[] {
	const roots: MdaiHeadingNode[] = [];
	const stack: MdaiHeadingNode[] = [];

	for (const token of scanMdaiElements(lines)) {
		if (token.kind === "mdai-separator") {
			stack.length = 0;
			continue;
		}
		if (token.kind === "text") {
			// Text after an `@Mdai Heading` is its `@Mdai Heading - Body - Text`.
			if (stack.length > 0) {
				stack[stack.length - 1].fenced.push(
					...fencedMdaiHeadings(token.lines, {
						lineOffset: lineOffset + token.lineIndex,
					}),
				);
			}
			continue;
		}
		if (token.level < MDAI_HEADING_NODE_MIN_LEVEL) {
			continue;
		}
		// Pop through each `@Mdai Heading` of the same level or deeper. A shallower
		// open one stays, so H4 under H2 is that H2's child.
		while (stack.length > 0 && stack[stack.length - 1].level >= token.level) {
			stack.pop();
		}
		const node: MdaiHeadingNode = {
			level: token.level,
			mdaiHeading: token.mdaiHeading,
			normalizedMdaiHeading: normalizeAddress(token.mdaiHeading),
			line: lineOffset + token.lineIndex,
			children: [],
			fenced: [],
		};
		if (stack.length === 0) {
			roots.push(node);
		} else {
			stack[stack.length - 1].children.push(node);
		}
		stack.push(node);
	}
	return roots;
}

export function collectMdaiHeadingPathsFromText(text: string): MdaiHeadingNode[] {
	return buildMdaiHeadingTree(splitLines(text), { lineOffset: 0 });
}

export async function collectMdaiHeadingPaths(
	absolutePath: string,
): Promise<MdaiHeadingNode[]> {
	let text: string;
	try {
		text = await fs.promises.readFile(absolutePath, "utf8");
	} catch {
		return [];
	}
	return collectMdaiHeadingPathsFromText(text);
}

// ---------------------------------------------------------------------------
// `@Mdai Heading` lookup
// ---------------------------------------------------------------------------

export class MdaiAmbiguousAddressError extends Error {
	constructor(message: string) {
		super(message);
		this.name = "MdaiAmbiguousAddressError";
	}
}

// `@Concept Reference Standard - Resolution`: a segment that two `@Mdai Heading`s
// match is ambiguous, and names neither.
function matchMdaiHeading(
	nodes: MdaiHeadingNode[],
	{ segment }: { segment: string },
): MdaiHeadingNode | undefined {
	const normalizedSegment = normalizeAddress(segment);
	const matches = nodes.filter((node) => node.normalizedMdaiHeading === normalizedSegment);
	if (matches.length > 1) {
		throw new MdaiAmbiguousAddressError(
			`${matches.length} \`@Mdai Heading\`s match ${JSON.stringify(segment)}`,
		);
	}
	return matches[0];
}

export function findMdaiHeadingByPath(
	tree: MdaiHeadingNode[],
	{ pathSegments }: { pathSegments: string[] },
): MdaiHeadingPathHit | undefined {
	if (pathSegments.length === 0) {
		return undefined;
	}

	let current: MdaiHeadingNode[] = tree;
	for (let segIdx = 0; segIdx < pathSegments.length; segIdx++) {
		const segment = pathSegments[segIdx];
		const hit = matchMdaiHeading(current, { segment });
		if (!hit) {
			return {
				line: -1,
				mdaiHeading: segment,
				failedSegment: segIdx,
			};
		}

		if (segIdx === pathSegments.length - 1) {
			return {
				line: hit.line,
				mdaiHeading: hit.mdaiHeading,
				failedSegment: undefined,
			};
		}

		current = [...hit.children, ...hit.fenced];
	}

	return undefined;
}

export function listMdaiHeadingsByPrefix(
	tree: MdaiHeadingNode[],
	{ pathPrefix }: { pathPrefix: string[] },
): MdaiHeadingNode[] {
	if (pathPrefix.length === 0) {
		return tree;
	}

	let current = tree;
	for (const segment of pathPrefix) {
		const hit = matchMdaiHeading(current, { segment });
		if (!hit) {
			return [];
		}

		current = [...hit.children, ...hit.fenced];
	}

	return current;
}

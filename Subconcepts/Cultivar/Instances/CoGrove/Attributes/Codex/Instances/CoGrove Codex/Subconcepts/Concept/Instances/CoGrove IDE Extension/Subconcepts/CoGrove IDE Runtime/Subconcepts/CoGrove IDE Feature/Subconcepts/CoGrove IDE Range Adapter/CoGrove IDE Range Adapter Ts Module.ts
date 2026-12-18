import * as vscode from "vscode";
import { findConceptReferences as _findConceptReferences } from "concept_reference_ts_module";
import type { ConceptReference as OffsetConceptReference } from "concept_reference_ts_module";
import {
	collectMdaiHeadingPathsFromText,
	type MdaiHeadingNode,
} from "mdai_heading_ts_module";
import { isSeparatorLine } from "mdai_element_ts_module";
import { liftMdai } from "mdai_preamble_ts_module";

const SEPARATED_LEVEL = 2;

// vscode.Range-based ConceptReference — the editor-coupled form produced by this
// adapter. Wraps the pure-text ConceptReference from concept_reference_ts_module by
// converting character-offset positions to vscode.Range via document.positionAt().
export interface ConceptReference {
	stem: string;
	stemRange: vscode.Range;
	mdaiHeading: string | null;
	mdaiHeadingRange: vscode.Range | null;
	mdaiHeadingPath: string[];
	fullRange: vscode.Range;
}

export function findConceptReferences(document: vscode.TextDocument): ConceptReference[] {
	const text = document.getText();
	const offsetConceptReferences = _findConceptReferences(text);
	return offsetConceptReferences.map((conceptReference) => adaptConceptReference(conceptReference, { document }));
}

function adaptConceptReference(
	conceptReference: OffsetConceptReference,
	{ document }: { document: vscode.TextDocument },
): ConceptReference {
	return {
		stem: conceptReference.stem,
		stemRange: new vscode.Range(
			document.positionAt(conceptReference.stemStart),
			document.positionAt(conceptReference.stemEnd),
		),
		mdaiHeading: conceptReference.mdaiHeading,
		mdaiHeadingRange:
			conceptReference.mdaiHeadingStart !== null && conceptReference.mdaiHeadingEnd !== null
				? new vscode.Range(
						document.positionAt(conceptReference.mdaiHeadingStart),
						document.positionAt(conceptReference.mdaiHeadingEnd),
				  )
				: null,
		mdaiHeadingPath: conceptReference.mdaiHeadingPath,
		fullRange: new vscode.Range(
			document.positionAt(conceptReference.fullStart),
			document.positionAt(conceptReference.fullEnd),
		),
	};
}

interface RawMdaiHeading {
	readonly line: number;
	readonly level: number;
	readonly mdaiHeading: string;
	readonly mdaiHeadingRange: vscode.Range;
}

function flattenTree(nodes: MdaiHeadingNode[]): Array<{ line: number; level: number; mdaiHeading: string }> {
	const out: Array<{ line: number; level: number; mdaiHeading: string }> = [];
	function walk(list: MdaiHeadingNode[]): void {
		for (const node of list) {
			out.push({ line: node.line, level: node.level, mdaiHeading: node.mdaiHeading });
			walk(node.children);
		}
	}
	walk(nodes);
	return out;
}

function parseMdaiHeadings(document: vscode.TextDocument): RawMdaiHeading[] {
	const text = document.getText();
	const out: RawMdaiHeading[] = [];

	const { mdaiFileTitle } = liftMdai(text);
	if (mdaiFileTitle !== null) {
		const first = document.lineAt(0).text;
		out.push({
			line: 0,
			level: 1,
			mdaiHeading: mdaiFileTitle,
			mdaiHeadingRange: new vscode.Range(0, 0, 0, first.length),
		});
	}

	for (const node of flattenTree(collectMdaiHeadingPathsFromText(text))) {
		const lineText = document.lineAt(node.line).text;
		out.push({
			line: node.line,
			level: node.level,
			mdaiHeading: node.mdaiHeading,
			mdaiHeadingRange: new vscode.Range(node.line, 0, node.line, lineText.length),
		});
	}

	return out;
}

export interface MdaiHeadingSpan {
	readonly line: number;
	readonly level: number;
	readonly mdaiHeading: string;
	readonly mdaiHeadingRange: vscode.Range;
	readonly endLine: number;
	readonly separatorLine: number | undefined;
}

export function mdaiHeadingSpans(document: vscode.TextDocument): MdaiHeadingSpan[] {
	const mdaiHeadings = parseMdaiHeadings(document);
	return mdaiHeadings.map((raw, index) => ({
		line: raw.line,
		level: raw.level,
		mdaiHeading: raw.mdaiHeading,
		mdaiHeadingRange: raw.mdaiHeadingRange,
		endLine: mdaiHeadingBodyEndLine(mdaiHeadings, {
			startIdx: index,
			level: raw.level,
			totalLines: document.lineCount,
		}),
		separatorLine:
			raw.level === SEPARATED_LEVEL
				? separatorAbove(document, { mdaiHeadingLine: raw.line })
				: undefined,
	}));
}

function separatorAbove(
	document: vscode.TextDocument,
	{ mdaiHeadingLine }: { mdaiHeadingLine: number },
): number | undefined {
	let line = mdaiHeadingLine - 1;
	if (line >= 0 && document.lineAt(line).isEmptyOrWhitespace) {
		line -= 1;
	}
	return line >= 0 && isSeparatorLine(document.lineAt(line).text) ? line : undefined;
}

function mdaiHeadingBodyEndLine(
	mdaiHeadings: RawMdaiHeading[],
	{
		startIdx,
		level,
		totalLines,
	}: { startIdx: number; level: number; totalLines: number },
): number {
	for (let j = startIdx + 1; j < mdaiHeadings.length; j++) {
		if (mdaiHeadings[j].level <= level) {
			return Math.max(mdaiHeadings[startIdx].line, mdaiHeadings[j].line - 1);
		}
	}
	return Math.max(mdaiHeadings[startIdx].line, totalLines - 1);
}

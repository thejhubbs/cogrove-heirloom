import * as path from "path";
import * as vscode from "vscode";
import {
	MdaiAmbiguousAddressError,
	collectMdaiHeadingPaths,
	mdaiHeadingAddress,
	listMdaiHeadingsByPrefix,
} from "mdai_heading_ts_module";
import type { GroveRoot, GroveRoots } from "cogrove_ide_grove_root_ts_module";
import { resolveSystemProbeRecordPath } from "cultivar_ts_module";

const MDAI_SELECTOR: vscode.DocumentSelector = { language: "mdai" };
// Trigger on @ (stem), space (before sep), - (sep), space (after sep only)
const TRIGGER_CHARACTERS = ["@", " ", "-"];

const BACKTICK_PREFIX_REGEX = /`@([^`]*)$/;
// The grammar of a `@Concept Reference Standard - Format - Heading Path`: first ` - `
// splits stem | remainder, further ` - ` split remainder into segments. Match ` - ` only (no `.`).
const MDAI_HEADING_SEP_REGEX = /^(.+?)(\s+-\s+)(.*)$/;

export function registerCompletion(roots: GroveRoots): vscode.Disposable {
	return vscode.languages.registerCompletionItemProvider(
		MDAI_SELECTOR,
		new ConceptCompletionProvider(roots),
		...TRIGGER_CHARACTERS,
	);
}

interface StemMode {
	mode: "stem";
	replaceRange: vscode.Range;
}

interface MdaiHeadingMode {
	mode: "mdai-heading";
	stem: string;
	pathPrefix: string[]; // segments collected so far
	replaceRange: vscode.Range;
}

type InProgress = StemMode | MdaiHeadingMode;

class ConceptCompletionProvider implements vscode.CompletionItemProvider {
	constructor(private readonly roots: GroveRoots) {}

	async provideCompletionItems(
		document: vscode.TextDocument,
		position: vscode.Position,
	): Promise<vscode.CompletionList | undefined> {
		const inProgress = detectInProgress(document, { position });
		if (inProgress === undefined) {
			return undefined;
		}
		const root = await this.roots.rootFor(document);
		if (root === undefined || !root.lifecycle.ready) {
			return undefined;
		}
		if (inProgress.mode === "stem") {
			return this.provideStems(inProgress, { root });
		}
		return this.provideMdaiHeadings(inProgress, { root });
	}

	private provideStems(inProgress: StemMode, { root }: { root: GroveRoot }): vscode.CompletionList {
		const items: vscode.CompletionItem[] = [];
		for (const systemProbeRecord of root.index.allSystemProbeRecords()) {
			const stem = path.parse(systemProbeRecord.path).name;
			const item = new vscode.CompletionItem(stem, vscode.CompletionItemKind.Class);
			if (systemProbeRecord.mdai_file_title != null) {
				item.detail = systemProbeRecord.mdai_file_title;
			}
			if (systemProbeRecord.definition != null) {
				const md = new vscode.MarkdownString();
				md.appendMarkdown(systemProbeRecord.definition);
				item.documentation = md;
			}
			item.range = inProgress.replaceRange;
			items.push(item);
		}
		return new vscode.CompletionList(items, false);
	}

	private async provideMdaiHeadings(
		inProgress: MdaiHeadingMode,
		{ root }: { root: GroveRoot },
	): Promise<vscode.CompletionList | undefined> {
		const systemProbeRecord = root.index.lookup(inProgress.stem);
		if (systemProbeRecord === undefined) {
			return undefined;
		}
		const absolutePath = resolveSystemProbeRecordPath(systemProbeRecord, { discovery: root.discovery });

		// Build the tree once
		const tree = await collectMdaiHeadingPaths(absolutePath);
		if (tree.length === 0) {
			return undefined;
		}

		// Get next-segment children under the current path prefix. An ambiguous
		// prefix names no one `@Mdai Heading`, so it has no children to offer.
		let nextSegments: ReturnType<typeof listMdaiHeadingsByPrefix>;
		try {
			nextSegments = listMdaiHeadingsByPrefix(tree, { pathPrefix: inProgress.pathPrefix });
		} catch (error) {
			if (error instanceof MdaiAmbiguousAddressError) {
				return undefined;
			}
			throw error;
		}
		const items: vscode.CompletionItem[] = [];

		for (const node of nextSegments) {
			const item = new vscode.CompletionItem(
				mdaiHeadingAddress(node.mdaiHeading),
				vscode.CompletionItemKind.Property,
			);
			item.detail = `H${node.level}`;
			if (node.children.length > 0) {
				item.detail += ` (has ${node.children.length} child${node.children.length > 1 ? "ren" : ""})`;
			}
			item.range = inProgress.replaceRange;
			items.push(item);
		}

		return new vscode.CompletionList(items, false);
	}
}

function detectInProgress(
	document: vscode.TextDocument,
	{ position }: { position: vscode.Position },
): InProgress | undefined {
	const linePrefix = document.lineAt(position).text.slice(0, position.character);

	const match = BACKTICK_PREFIX_REGEX.exec(linePrefix);
	if (match === null) {
		return undefined;
	}

	const soFar = match[1];
	const conceptReferenceStart = position.character - soFar.length;

	const sepMatch = soFar.match(MDAI_HEADING_SEP_REGEX);
	if (sepMatch !== null && sepMatch[1].length > 0) {
		const stem = sepMatch[1];
		const sepLen = sepMatch[2].length;
		const remainderAfterSep = sepMatch[3]; // everything after the first ` - `

		// Parse the remainder into segments (further ` - ` splits)
		const pathPrefix = remainderAfterSep
			.split(/\s+-\s+/)
			.filter((seg) => seg.length > 0);

		const mdaiHeadingStart = conceptReferenceStart + stem.length + sepLen + remainderAfterSep.length;
		return {
			mode: "mdai-heading",
			stem,
			pathPrefix,
			replaceRange: new vscode.Range(
				new vscode.Position(position.line, mdaiHeadingStart),
				position,
			),
		};
	}

	return {
		mode: "stem",
		replaceRange: new vscode.Range(new vscode.Position(position.line, conceptReferenceStart), position),
	};
}

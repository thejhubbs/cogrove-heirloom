import * as fs from "fs";
import * as vscode from "vscode";
import { splitLines } from "mdai_file_ts_module";
import { liftMdai } from "mdai_preamble_ts_module";
import { extractMdaiHeadingBodyText } from "mdai_heading_ts_module";
import { findConceptReferences } from "cogrove_ide_range_adapter_ts_module";
import { resolveConceptReference } from "cogrove_ide_resolver_ts_module";
import type { ResolveResult } from "cogrove_ide_resolver_ts_module";
import type { GroveRoots } from "cogrove_ide_grove_root_ts_module";

const MDAI_SELECTOR: vscode.DocumentSelector = { language: "mdai" };

export function registerHover(roots: GroveRoots): vscode.Disposable {
	return vscode.languages.registerHoverProvider(MDAI_SELECTOR, new ConceptHoverProvider(roots));
}

class ConceptHoverProvider implements vscode.HoverProvider {
	constructor(private readonly roots: GroveRoots) {}

	async provideHover(
		document: vscode.TextDocument,
		position: vscode.Position,
	): Promise<vscode.Hover | undefined> {
		const root = await this.roots.rootFor(document);
		if (root === undefined || !root.lifecycle.ready) {
			return undefined;
		}
		for (const conceptReference of findConceptReferences(document)) {
			if (!conceptReference.fullRange.contains(position)) {
				continue;
			}
			const result = await resolveConceptReference(conceptReference, {
				index: root.index,
				discovery: root.discovery,
			});
			if (result.kind === "unresolved-concept") {
				const collision = root.index.collisions.find((c) => c.stem === conceptReference.stem);
				if (!collision) {
					return undefined;
				}
				const paths = collision.systemProbeRecords.map((r) => r.path);
				const message = [`Several files share the name "${collision.stem}".`, ...paths].join("\n");
				return new vscode.Hover(new vscode.MarkdownString().appendText(message), conceptReference.fullRange);
			}
			const contents = await renderHover(result);
			if (contents === undefined) {
				return undefined;
			}
			return new vscode.Hover(contents, conceptReference.fullRange);
		}
		return undefined;
	}
}

async function renderHover(
	result: Exclude<ResolveResult, { kind: "unresolved-concept" }>,
): Promise<vscode.MarkdownString | undefined> {
	let text: string;
	try {
		text = await fs.promises.readFile(result.location.uri.fsPath, "utf8");
	} catch {
		return undefined;
	}

	const lifted = liftMdai(text);
	const conceptMdaiFileTitle = lifted.mdaiFileTitle ?? result.conceptReference.stem;
	const md = new vscode.MarkdownString();
	md.isTrusted = false;
	md.supportHtml = false;

	switch (result.kind) {
		case "mdai-heading": {
			const pathStr =
				result.conceptReference.mdaiHeadingPath.length > 0
					? result.conceptReference.mdaiHeadingPath.join(" > ")
					: result.mdaiHeadingHit.mdaiHeading;
			md.appendMarkdown(`### ${conceptMdaiFileTitle} — ${pathStr}\n\n`);
			const lines = splitLines(text);
			const mdaiHeadingBodyText = extractMdaiHeadingBodyText(lines, {
				mdaiHeadingBodyStart: result.mdaiHeadingHit.line + 1,
				linesEnd: lines.length,
			});
			if (mdaiHeadingBodyText !== null) {
				md.appendMarkdown(mdaiHeadingBodyText);
			}
			return md;
		}
		case "concept":
		case "mdai-heading-not-found":
		case "mdai-heading-ambiguous": {
			md.appendMarkdown(`### ${conceptMdaiFileTitle}\n\n`);
			if (lifted.definition !== null) {
				md.appendMarkdown(lifted.definition);
			}
			if (result.kind === "mdai-heading-not-found") {
				const pathDisplay =
					result.conceptReference.mdaiHeadingPath.length > 0
						? result.conceptReference.mdaiHeadingPath.join(" - ")
						: result.mdaiHeading;
				md.appendMarkdown(`\n\n---\n\nMdai Heading not found: \`${pathDisplay}\``);
			}
			if (result.kind === "mdai-heading-ambiguous") {
				md.appendMarkdown(
					`\n\n---\n\nMdai Heading ambiguous: \`${result.conceptReference.mdaiHeadingPath.join(" - ")}\``,
				);
			}
			return md;
		}
	}
}

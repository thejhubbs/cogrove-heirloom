import * as vscode from "vscode";
import { findConceptReferences } from "cogrove_ide_range_adapter_ts_module";
import { resolveConceptReference } from "cogrove_ide_resolver_ts_module";
import type { GroveRoots } from "cogrove_ide_grove_root_ts_module";

const MDAI_SELECTOR: vscode.DocumentSelector = { language: "mdai" };

export function registerNavigation(roots: GroveRoots): vscode.Disposable[] {
	return [
		vscode.languages.registerDocumentLinkProvider(MDAI_SELECTOR, new ConceptLinkProvider(roots)),
		vscode.languages.registerDefinitionProvider(MDAI_SELECTOR, new ConceptDefinitionProvider(roots)),
	];
}

class ConceptLinkProvider implements vscode.DocumentLinkProvider {
	constructor(private readonly roots: GroveRoots) {}

	async provideDocumentLinks(document: vscode.TextDocument): Promise<vscode.DocumentLink[]> {
		const root = await this.roots.rootFor(document);
		if (root === undefined || !root.lifecycle.ready) {
			return [];
		}
		const links: vscode.DocumentLink[] = [];
		for (const conceptReference of findConceptReferences(document)) {
			const result = await resolveConceptReference(conceptReference, {
				index: root.index,
				discovery: root.discovery,
			});
			if (result.kind === "unresolved-concept") {
				continue;
			}
			const target = locationToUri(result.location);
			const link = new vscode.DocumentLink(conceptReference.stemRange, target);
			link.tooltip = tooltipFor(result);
			links.push(link);
		}
		return links;
	}
}

class ConceptDefinitionProvider implements vscode.DefinitionProvider {
	constructor(private readonly roots: GroveRoots) {}

	async provideDefinition(
		document: vscode.TextDocument,
		position: vscode.Position,
	): Promise<vscode.Location | undefined> {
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
				return undefined;
			}
			return result.location;
		}
		return undefined;
	}
}

function locationToUri(location: vscode.Location): vscode.Uri {
	const line = location.range.start.line;
	if (line === 0) {
		return location.uri;
	}
	return location.uri.with({ fragment: `L${line + 1}` });
}

function tooltipFor(
	result: Exclude<Awaited<ReturnType<typeof resolveConceptReference>>, { kind: "unresolved-concept" }>,
): string {
	if (result.kind === "mdai-heading") {
		// Show full path if available
		if (result.conceptReference.mdaiHeadingPath.length > 0) {
			const pathStr = result.conceptReference.mdaiHeadingPath.join(" > ");
			return `Jump to ${result.conceptReference.stem} — ${pathStr}`;
		}
		return `Jump to ${result.conceptReference.stem} — ${result.mdaiHeadingHit.mdaiHeading}`;
	}
	if (result.kind === "mdai-heading-not-found") {
		let pathDisplay: string;
		if (result.conceptReference.mdaiHeadingPath.length > 0) {
			pathDisplay = result.conceptReference.mdaiHeadingPath.join(" - ");
		} else {
			pathDisplay = result.mdaiHeading;
		}
		return `Jump to ${result.conceptReference.stem} (Mdai Heading "${pathDisplay}" not found)`;
	}
	if (result.kind === "mdai-heading-ambiguous") {
		const pathDisplay = result.conceptReference.mdaiHeadingPath.join(" - ");
		return `Jump to ${result.conceptReference.stem} (Mdai Heading "${pathDisplay}" is ambiguous)`;
	}
	return `Jump to ${result.conceptReference.stem}`;
}

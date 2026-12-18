import * as vscode from "vscode";
import { mdaiHeadingSpans } from "cogrove_ide_range_adapter_ts_module";

const MDAI_SELECTOR: vscode.DocumentSelector = { language: "mdai" };
const INDENT_STEP = "  ";
const MARGIN_LEVEL = 2;

class MdaiIndentationProvider implements vscode.InlayHintsProvider {
	public provideInlayHints(
		document: vscode.TextDocument,
		range: vscode.Range,
		_token: vscode.CancellationToken,
	): vscode.InlayHint[] {
		const depths = lineDepths(document);
		const hints: vscode.InlayHint[] = [];
		for (let line = range.start.line; line <= range.end.line; line++) {
			if (depths[line] === 0 || document.lineAt(line).isEmptyOrWhitespace) {
				continue;
			}
			hints.push(new vscode.InlayHint(new vscode.Position(line, 0), INDENT_STEP.repeat(depths[line])));
		}
		return hints;
	}
}

function lineDepths(document: vscode.TextDocument): number[] {
	const depths = new Array<number>(document.lineCount).fill(0);
	const spans = mdaiHeadingSpans(document);
	// Each `@Mdai Heading` arrives in document order, so a child overwrites the
	// `@Mdai Heading - Body` depth its parent wrote across the child's lines.
	for (const span of spans) {
		depths[span.line] = Math.max(0, span.level - MARGIN_LEVEL);
		for (let line = span.line + 1; line <= span.endLine; line++) {
			depths[line] = Math.max(0, span.level - MARGIN_LEVEL + 1);
		}
	}
	for (const span of spans) {
		if (span.separatorLine !== undefined) {
			depths[span.separatorLine] = 0;
		}
	}
	return depths;
}

export function registerIndentation(): vscode.Disposable {
	return vscode.languages.registerInlayHintsProvider(MDAI_SELECTOR, new MdaiIndentationProvider());
}

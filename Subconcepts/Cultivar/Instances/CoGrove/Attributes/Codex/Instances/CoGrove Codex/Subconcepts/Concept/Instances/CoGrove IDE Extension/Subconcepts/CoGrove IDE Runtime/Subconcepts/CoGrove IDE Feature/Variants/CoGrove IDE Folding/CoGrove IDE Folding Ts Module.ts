import * as vscode from "vscode";
import { mdaiHeadingSpans, type MdaiHeadingSpan } from "cogrove_ide_range_adapter_ts_module";

const MDAI_SELECTOR: vscode.DocumentSelector = { language: "mdai" };

class MdaiFoldingProvider implements vscode.FoldingRangeProvider {
	public provideFoldingRanges(
		document: vscode.TextDocument,
		_context: vscode.FoldingContext,
		_token: vscode.CancellationToken,
	): vscode.FoldingRange[] {
		const spans = mdaiHeadingSpans(document);
		const separatorLines = new Set<number>();
		for (const span of spans) {
			if (span.separatorLine !== undefined) {
				separatorLines.add(span.separatorLine);
			}
		}
		const ranges: vscode.FoldingRange[] = [];
		for (const span of spans) {
			const endLine = lastContentLine(document, { span, separatorLines });
			// An `@Mdai Heading` with only blank lines under it is not a fold. A range
			// whose end is not past its start is invalid and the editor drops it.
			if (endLine <= span.line) {
				continue;
			}
			ranges.push(new vscode.FoldingRange(span.line, endLine));
		}
		return ranges;
	}
}

// Blank lines and the `---` introducing the next H2 trail an `@Mdai Heading - Body`
// without belonging to it, so a collapsed one keeps its spacing and divider.
function lastContentLine(
	document: vscode.TextDocument,
	{ span, separatorLines }: { span: MdaiHeadingSpan; separatorLines: Set<number> },
): number {
	let line = span.endLine;
	while (
		line > span.line &&
		(document.lineAt(line).isEmptyOrWhitespace || separatorLines.has(line))
	) {
		line -= 1;
	}
	return line;
}

export function registerFolding(): vscode.Disposable {
	return vscode.languages.registerFoldingRangeProvider(MDAI_SELECTOR, new MdaiFoldingProvider());
}

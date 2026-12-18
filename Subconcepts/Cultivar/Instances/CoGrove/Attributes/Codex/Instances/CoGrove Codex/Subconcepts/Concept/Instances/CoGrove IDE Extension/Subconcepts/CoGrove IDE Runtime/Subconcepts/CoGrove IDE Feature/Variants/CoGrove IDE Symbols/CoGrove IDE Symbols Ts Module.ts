import * as vscode from "vscode";
import { mdaiHeadingSpans, type MdaiHeadingSpan } from "cogrove_ide_range_adapter_ts_module";

const MDAI_SELECTOR: vscode.DocumentSelector = { language: "mdai" };

interface PendingMdaiHeading {
	readonly level: number;
	readonly symbol: vscode.DocumentSymbol;
}

class MdaiSymbolProvider implements vscode.DocumentSymbolProvider {
	public provideDocumentSymbols(
		document: vscode.TextDocument,
		_token: vscode.CancellationToken,
	): vscode.DocumentSymbol[] {
		return nest(mdaiHeadingSpans(document));
	}
}

function nest(spans: MdaiHeadingSpan[]): vscode.DocumentSymbol[] {
	const roots: vscode.DocumentSymbol[] = [];
	const stack: PendingMdaiHeading[] = [];

	for (const span of spans) {
		const fullRange = new vscode.Range(span.line, 0, span.endLine, 0);
		const symbol = new vscode.DocumentSymbol(
			span.mdaiHeading,
			"",
			vscode.SymbolKind.String,
			fullRange,
			span.mdaiHeadingRange,
		);

		while (stack.length > 0 && stack[stack.length - 1].level >= span.level) {
			stack.pop();
		}

		if (stack.length === 0) {
			roots.push(symbol);
		} else {
			stack[stack.length - 1].symbol.children.push(symbol);
		}
		stack.push({ level: span.level, symbol });
	}

	return roots;
}

export function registerSymbols(): vscode.Disposable {
	return vscode.languages.registerDocumentSymbolProvider(
		MDAI_SELECTOR,
		new MdaiSymbolProvider(),
		{ label: "Mdai Headings" },
	);
}

import * as path from "path";
import * as vscode from "vscode";
import { ConceptIndex } from "cogrove_ide_index_ts_module";
import { findConceptReferences } from "cogrove_ide_range_adapter_ts_module";
import type { ConceptReference } from "cogrove_ide_range_adapter_ts_module";
import { viewOf } from "quality_gate_ts_module";
import type { GateFinding } from "quality_gate_ts_module";
import type { GroveRoot, GroveRoots } from "cogrove_ide_grove_root_ts_module";

const COLLECTION_NAME = "cogrove-ide";
// A finding of `@Mdai Linter` carries the source `mdai`, and each other the name of its gate.
const MDAI_SOURCE = "mdai";
const MDAI_GATE = "Mdai Gate";
// The ruff, ESLint and TypeScript extensions mark these as a file is typed, so the
// editor would show each twice. The verdict still counts them.
const MARKED_BY_THEIR_OWN_EXTENSION = new Set(["ruff", "eslint", "typecheck"]);
const MDAI_SELECTOR: vscode.DocumentSelector = { language: "mdai" };

const CODE_CONCEPT_REFERENCE_BROKEN = "concept-reference-broken";
const CONCEPT_REFERENCE_CODE_PREFIX = "concept-reference-";
// The `@Concept Reference` a finding's message quotes, as the file wrote it.
const QUOTED_CONCEPT_REFERENCE = /`@([^`]+)`/;

// A range may reach past a line's end: the editor clamps it, and a file with
// no open document has no line length to read.
const LINE_END = Number.MAX_SAFE_INTEGER;

const NEAREST_SUGGESTION_COUNT = 3;
const MAX_SUGGESTION_DISTANCE = 5;

export function registerDiagnostics(roots: GroveRoots): vscode.Disposable {
	const driver = new DiagnosticsDriver(roots);
	const quickFix = vscode.languages.registerCodeActionsProvider(
		MDAI_SELECTOR,
		new ConceptQuickFixProvider(roots),
		{ providedCodeActionKinds: [vscode.CodeActionKind.QuickFix] },
	);
	return vscode.Disposable.from(driver, quickFix);
}

// What the kept runs of one root's `@Quality Gate` found in one file.
interface FileMarks {
	root: GroveRoot;
	uri: vscode.Uri;
	findings: GateFinding[];
}

class DiagnosticsDriver implements vscode.Disposable {
	private readonly collection: vscode.DiagnosticCollection;
	private readonly disposables: vscode.Disposable[] = [];
	// Keyed by the file's uri, so the next run clears the files it no longer
	// names, a dropped root's files go with it, and a document opened between
	// two runs is marked from the last one.
	private readonly marked = new Map<string, FileMarks>();

	constructor(private readonly roots: GroveRoots) {
		this.collection = vscode.languages.createDiagnosticCollection(COLLECTION_NAME);
		this.disposables.push(this.collection);

		this.disposables.push(
			vscode.workspace.onDidOpenTextDocument((doc) => this.opened(doc)),
			this.roots.onDidGate((root) => this.setRoot(root)),
			this.roots.onDidDrop((root) => this.clearRoot(root)),
		);

		for (const doc of vscode.workspace.textDocuments) {
			this.opened(doc);
		}
	}

	private opened(document: vscode.TextDocument): void {
		// A file's root is made here, and its first build brings the first run of the fast tier.
		void this.roots.rootFor(document);
		const marks = this.marked.get(document.uri.toString());
		if (marks !== undefined) {
			this.collection.set(marks.uri, diagnosticsFor(marks, { document }));
		}
	}

	private setRoot(root: GroveRoot): void {
		const view = viewOf(root.results);
		const next = new Map<string, FileMarks>();
		const marksAt = (rel: string): FileMarks => {
			const uri = vscode.Uri.file(path.join(root.discovery.groveFolderRoot, rel));
			const key = uri.toString();
			let marks = next.get(key);
			if (marks === undefined) {
				marks = { root, uri, findings: [] };
				next.set(key, marks);
			}
			return marks;
		};
		for (const finding of view.findings) {
			if (!MARKED_BY_THEIR_OWN_EXTENSION.has(finding.check)) {
				marksAt(finding.path).findings.push(finding);
			}
		}

		for (const [key, marks] of this.marked) {
			if (marks.root === root && !next.has(key)) {
				this.collection.delete(marks.uri);
				this.marked.delete(key);
			}
		}
		const open = new Map(vscode.workspace.textDocuments.map((doc) => [doc.uri.toString(), doc]));
		for (const [key, marks] of next) {
			this.marked.set(key, marks);
			this.collection.set(marks.uri, diagnosticsFor(marks, { document: open.get(key) }));
		}
	}

	private clearRoot(root: GroveRoot): void {
		for (const [key, marks] of this.marked) {
			if (marks.root === root) {
				this.collection.delete(marks.uri);
				this.marked.delete(key);
			}
		}
	}

	dispose(): void {
		for (const d of this.disposables) {
			d.dispose();
		}
	}
}

function diagnosticsFor(
	marks: FileMarks,
	{ document }: { document: vscode.TextDocument | undefined },
): vscode.Diagnostic[] {
	const diagnostics: vscode.Diagnostic[] = [];
	// Each `@Concept Reference` in the open document, by the name written between its
	// backticks. A file with no open document has none to narrow to.
	const conceptReferences =
		document === undefined
			? []
			: findConceptReferences(document).map((conceptReference) => ({
					conceptReference,
					written: document.getText(conceptReference.fullRange).slice(2, -1),
			  }));
	const taken = new Set<ConceptReference>();
	for (const finding of marks.findings) {
		const conceptReference = quotedConceptReference(finding, { conceptReferences, taken });
		diagnostics.push(
			diagnostic({
				range: conceptReference === undefined ? lineRange(finding) : conceptReferenceRange(conceptReference, { code: finding.code }),
				message: finding.message,
				severity:
					finding.severity === "error"
						? vscode.DiagnosticSeverity.Error
						: vscode.DiagnosticSeverity.Warning,
				code: finding.code,
				source: finding.gate === MDAI_GATE ? MDAI_SOURCE : finding.gate,
			}),
		);
	}
	return diagnostics;
}

function diagnostic({
	range,
	message,
	severity,
	code,
	source,
}: {
	range: vscode.Range;
	message: string;
	severity: vscode.DiagnosticSeverity;
	code: string;
	source: string;
}): vscode.Diagnostic {
	const diag = new vscode.Diagnostic(range, message, severity);
	diag.code = code;
	diag.source = source;
	return diag;
}

// A finding with no line is marked on the first line of the file it names.
function lineRange(finding: GateFinding): vscode.Range {
	const start = (finding.start_line ?? 1) - 1;
	const end = (finding.end_line ?? finding.start_line ?? 1) - 1;
	return new vscode.Range(start, 0, end, LINE_END);
}

// The `@Concept Reference` a finding quotes, on the finding's line. Two findings
// that quote the same text on one line take one `@Concept Reference` each, in order.
function quotedConceptReference(
	finding: GateFinding,
	{ conceptReferences, taken }: { conceptReferences: Array<{ conceptReference: ConceptReference; written: string }>; taken: Set<ConceptReference> },
): ConceptReference | undefined {
	if (!finding.code.startsWith(CONCEPT_REFERENCE_CODE_PREFIX)) {
		return undefined;
	}
	const quoted = QUOTED_CONCEPT_REFERENCE.exec(finding.message)?.[1];
	if (quoted === undefined) {
		return undefined;
	}
	const found = conceptReferences.find(
		({ conceptReference, written }) =>
			!taken.has(conceptReference) &&
			conceptReference.fullRange.start.line === (finding.start_line ?? 1) - 1 &&
			written === quoted,
	);
	if (found !== undefined) {
		taken.add(found.conceptReference);
	}
	return found?.conceptReference;
}

// An unknown stem is marked alone, so the quick fix replaces it. Each other
// `@Concept Reference` finding marks the `@Mdai Heading` the `@Concept Reference`
// names, or the whole of it where it names none.
function conceptReferenceRange(conceptReference: ConceptReference, { code }: { code: string }): vscode.Range {
	if (code === CODE_CONCEPT_REFERENCE_BROKEN) {
		return conceptReference.stemRange;
	}
	return conceptReference.mdaiHeadingRange ?? conceptReference.fullRange;
}

class ConceptQuickFixProvider implements vscode.CodeActionProvider {
	constructor(private readonly roots: GroveRoots) {}

	async provideCodeActions(
		document: vscode.TextDocument,
		_range: vscode.Range | vscode.Selection,
		context: vscode.CodeActionContext,
	): Promise<vscode.CodeAction[]> {
		const root = await this.roots.rootFor(document);
		if (root === undefined) {
			return [];
		}
		const actions: vscode.CodeAction[] = [];
		for (const diag of context.diagnostics) {
			if (diag.source !== MDAI_SOURCE || diag.code !== CODE_CONCEPT_REFERENCE_BROKEN) {
				continue;
			}
			// A finding left on its whole line names no stem to replace.
			if (!findConceptReferences(document).some((conceptReference) => conceptReference.stemRange.isEqual(diag.range))) {
				continue;
			}
			const target = document.getText(diag.range);
			for (const candidate of nearestStems(target, { index: root.index })) {
				const action = new vscode.CodeAction(
					`Replace with \`${candidate}\``,
					vscode.CodeActionKind.QuickFix,
				);
				action.edit = new vscode.WorkspaceEdit();
				action.edit.replace(document.uri, diag.range, candidate);
				action.diagnostics = [diag];
				actions.push(action);
			}
		}
		return actions;
	}
}

function nearestStems(target: string, { index }: { index: ConceptIndex }): string[] {
	const lowered = target.toLowerCase();
	const scored: Array<{ stem: string; dist: number }> = [];
	for (const stem of index.allStems()) {
		const dist = levenshtein({ a: lowered, b: stem.toLowerCase() });
		if (dist > MAX_SUGGESTION_DISTANCE) {
			continue;
		}
		scored.push({ stem, dist });
	}
	scored.sort((a, b) => a.dist - b.dist || a.stem.localeCompare(b.stem));
	return scored.slice(0, NEAREST_SUGGESTION_COUNT).map((s) => s.stem);
}

function levenshtein({ a, b }: { a: string; b: string }): number {
	if (a === b) {
		return 0;
	}
	if (a.length === 0) {
		return b.length;
	}
	if (b.length === 0) {
		return a.length;
	}
	let prev: number[] = new Array(a.length + 1);
	let curr: number[] = new Array(a.length + 1);
	for (let j = 0; j <= a.length; j++) {
		prev[j] = j;
	}
	for (let i = 1; i <= b.length; i++) {
		curr[0] = i;
		for (let j = 1; j <= a.length; j++) {
			const cost = a.charAt(j - 1) === b.charAt(i - 1) ? 0 : 1;
			curr[j] = Math.min(prev[j - 1] + cost, curr[j - 1] + 1, prev[j] + 1);
		}
		[prev, curr] = [curr, prev];
	}
	return prev[a.length];
}

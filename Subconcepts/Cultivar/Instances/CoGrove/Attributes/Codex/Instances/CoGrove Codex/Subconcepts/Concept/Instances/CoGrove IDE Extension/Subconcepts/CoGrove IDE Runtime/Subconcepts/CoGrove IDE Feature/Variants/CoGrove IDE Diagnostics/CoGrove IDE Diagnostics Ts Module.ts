import { createHash } from "crypto";
import { readFile } from "fs/promises";
import * as path from "path";
import * as vscode from "vscode";
import { ConceptIndex } from "cogrove_ide_index_ts_module";
import { findConceptReferences } from "cogrove_ide_range_adapter_ts_module";
import type { ConceptReference } from "cogrove_ide_range_adapter_ts_module";
import { readResults, viewOf } from "quality_gate_ts_module";
import type { GateFinding } from "quality_gate_ts_module";
import type { GroveRoot, GroveRoots } from "cogrove_ide_grove_root_ts_module";

const APPLY_FIX = "cogrove-ide.replaceConcept";
const COLLECTION_NAME = "cogrove-ide";
// A finding of `@Mdai Linter` carries the source `mdai`, and each other the name of its gate.
const MDAI_SOURCE = "mdai";
const MDAI_GATE = "Mdai Gate";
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
	const provider = new ConceptQuickFixProvider(driver);
	const quickFix = vscode.languages.registerCodeActionsProvider(
		MDAI_SELECTOR,
		provider,
		{ providedCodeActionKinds: [vscode.CodeActionKind.QuickFix] },
	);
	const apply = vscode.commands.registerCommand(APPLY_FIX, (fix: Fix) => provider.apply(fix));
	return vscode.Disposable.from(driver, quickFix, apply);
}

// A change to either the saved file or the open text can move a line.
interface FileMarks {
	root: GroveRoot;
	uri: vscode.Uri;
	findings: GateFinding[];
	revision: number;
}

function digest(contents: string | Buffer): string {
	return createHash("sha256").update(contents).digest("hex");
}

async function matches(marks: FileMarks, { document }: { document?: vscode.TextDocument }): Promise<boolean> {
	const expected = marks.findings[0]?.content_sha256;
	if (!expected || marks.findings.some((finding) => finding.content_sha256 !== expected)) return false;
	if (document && digest(document.getText()) !== expected) return false;
	try {
		const saved = await readFile(marks.uri.fsPath);
		return digest(saved) === expected && (!document || (!document.isClosed && digest(document.getText()) === expected));
	} catch {
		return false;
	}
}

class DiagnosticsDriver implements vscode.Disposable {
	private readonly collection = vscode.languages.createDiagnosticCollection(COLLECTION_NAME);
	private readonly disposables: vscode.Disposable[];
	private readonly marked = new Map<string, FileMarks>();

	constructor(private readonly roots: GroveRoots) {
		const files = vscode.workspace.createFileSystemWatcher("**/*");
		this.disposables = [
			this.collection,
			files,
			files.onDidChange((uri) => this.refresh(uri)),
			files.onDidCreate((uri) => this.refresh(uri)),
			files.onDidDelete((uri) => this.refresh(uri)),
			vscode.workspace.onDidOpenTextDocument((doc) => this.opened(doc)),
			vscode.workspace.onDidChangeTextDocument(({ document }) => this.refresh(document.uri)),
			vscode.workspace.onDidSaveTextDocument((doc) => this.refresh(doc.uri)),
			vscode.workspace.onDidCloseTextDocument((doc) => this.refresh(doc.uri)),
			this.roots.onDidGate((root) => this.setRoot(root)),
			this.roots.onDidDrop((root) => this.clearRoot(root)),
		];
		for (const doc of vscode.workspace.textDocuments) this.opened(doc);
	}

	private opened(document: vscode.TextDocument): void {
		void this.roots.rootFor(document);
		this.refresh(document.uri);
	}

	private refresh(uri: vscode.Uri): void {
		const key = uri.toString();
		const marks = this.marked.get(key);
		if (!marks) return;
		const revision = ++marks.revision;
		this.collection.delete(uri);
		const document = vscode.workspace.textDocuments.find((doc) => !doc.isClosed && doc.uri.toString() === key);
		void matches(marks, { document }).then((same) => {
			if (same && this.marked.get(key) === marks && marks.revision === revision) {
				this.collection.set(uri, diagnosticsFor(marks, { document }));
			}
		});
	}

	private setRoot(root: GroveRoot): void {
		this.clearRoot(root);
		const next = new Map<string, FileMarks>();
		for (const finding of viewOf(root.results).findings) {
			if (finding.marked_by_extension || !finding.content_sha256) continue;
			if (path.isAbsolute(finding.path) || finding.path.split(/[\\/]/).includes("..")) continue;
			const uri = vscode.Uri.file(path.join(root.discovery.groveFolderRoot, finding.path));
			const key = uri.toString();
			const marks = next.get(key) ?? { root, uri, findings: [] as GateFinding[], revision: 0 };
			marks.findings.push(finding);
			next.set(key, marks);
		}
		for (const [key, marks] of next) {
			this.marked.set(key, marks);
			this.refresh(marks.uri);
		}
	}

	async forDocument(document: vscode.TextDocument): Promise<FileMarks | undefined> {
		const key = document.uri.toString();
		const marks = this.marked.get(key);
		if (marks === undefined) return undefined;
		const revision = marks.revision;
		if (!(await matches(marks, { document }))) return undefined;
		return this.marked.get(key) === marks && marks.revision === revision ? marks : undefined;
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
		this.marked.clear();
		for (const d of this.disposables) d.dispose();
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

interface Fix {
	uri: string;
	version: number;
	commit: string;
	artifact: string | null;
	message: string;
	line: number;
	column: number;
	replacement: string;
}

class ConceptQuickFixProvider implements vscode.CodeActionProvider {
	constructor(private readonly driver: DiagnosticsDriver) {}

	async provideCodeActions(
		document: vscode.TextDocument,
		_range: vscode.Range | vscode.Selection,
		context: vscode.CodeActionContext,
	): Promise<vscode.CodeAction[]> {
		const marks = await this.driver.forDocument(document);
		const version = marks?.root.results.version;
		if (!marks || !version) return [];
		const current = diagnosticsFor(marks, { document });
		const actions: vscode.CodeAction[] = [];
		for (const diag of context.diagnostics) {
			if (diag.source !== MDAI_SOURCE || diag.code !== CODE_CONCEPT_REFERENCE_BROKEN) continue;
			if (!current.some((item) => item.code === diag.code && item.message === diag.message && item.range.isEqual(diag.range))) continue;
			if (!findConceptReferences(document).some((ref) => ref.stemRange.isEqual(diag.range))) continue;
			const target = document.getText(diag.range);
			for (const candidate of nearestStems(target, { index: marks.root.index })) {
				const action = new vscode.CodeAction(`Replace with \`${candidate}\``, vscode.CodeActionKind.QuickFix);
				const fix: Fix = {
					uri: document.uri.toString(), version: document.version, message: diag.message,
					commit: version.commit, artifact: version.artifact_commit,
					line: diag.range.start.line, column: diag.range.start.character, replacement: candidate,
				};
				action.command = { title: action.title, command: APPLY_FIX, arguments: [fix] };
				action.diagnostics = [diag];
				actions.push(action);
			}
		}
		return actions;
	}

	async apply(fix: Fix): Promise<void> {
		// The menu may still be open after a save, a commit or another keystroke.
		const document = vscode.workspace.textDocuments.find((doc) => doc.uri.toString() === fix.uri);
		if (!document || document.version !== fix.version) return;
		const marks = await this.driver.forDocument(document);
		if (!marks) return;
		const results = await readResults(marks.root.discovery.groveFolderRoot).catch(() => undefined);
		if (results?.version?.commit !== fix.commit || results.version.artifact_commit !== fix.artifact) return;
		const findings = viewOf(results).findings.filter((finding) =>
			!finding.marked_by_extension && finding.path === marks.findings[0].path,
		);
		if (!findings.length || findings.some((finding) => finding.content_sha256 !== marks.findings[0].content_sha256)) return;
		const current = await this.driver.forDocument(document);
		if (current !== marks || document.version !== fix.version) return;
		const found = diagnosticsFor({ ...marks, findings }, { document }).find((diag) =>
			diag.source === MDAI_SOURCE && diag.code === CODE_CONCEPT_REFERENCE_BROKEN && diag.message === fix.message
			&& diag.range.start.line === fix.line && diag.range.start.character === fix.column,
		);
		if (!found || !findConceptReferences(document).some((ref) => ref.stemRange.isEqual(found.range))) return;
		if (!nearestStems(document.getText(found.range), { index: marks.root.index }).includes(fix.replacement)) return;
		const edit = new vscode.WorkspaceEdit();
		edit.replace(document.uri, found.range, fix.replacement);
		await vscode.workspace.applyEdit(edit);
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

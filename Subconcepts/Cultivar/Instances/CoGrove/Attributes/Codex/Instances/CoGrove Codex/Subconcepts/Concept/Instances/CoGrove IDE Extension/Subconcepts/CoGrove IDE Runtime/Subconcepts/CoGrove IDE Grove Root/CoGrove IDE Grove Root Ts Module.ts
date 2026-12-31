import * as path from "path";
import * as vscode from "vscode";
import {
	CULTIVAR_INSTANCES_REL, discoverCultivar, findGroveFolderRoot, isInCultivarTree, type CultivarDiscovery,
} from "cultivar_ts_module";
import type { IdeExtensionLogger } from "cogrove_ide_logger_ts_module";
import { BuildLifecycle } from "cogrove_ide_build_lifecycle_ts_module";
import { ConceptIndex } from "cogrove_ide_index_ts_module";
import { runProbe } from "system_probe_ts_module";
import type { ProbePayload } from "system_probe_ts_module";
import { readResults, runQualityGate, viewOf } from "quality_gate_ts_module";
import type { GatePayload, GateResults, GateTier } from "quality_gate_ts_module";


const POLL_MS = 2000;
const DEBOUNCE_MS = 500;
const WATCH_IGNORE = /[\\/](node_modules|dist|\.git)([\\/]|$)/;
const GLOB_META = /[*?{}[]/g;

export interface GroveRoot {
	readonly discovery: CultivarDiscovery;
	readonly lifecycle: BuildLifecycle<ProbePayload>;
	readonly index: ConceptIndex;
	// The run of the `@Quality Gate` kept for each `@Quality Gate - Tier`, whoever started it.
	readonly results: GateResults;
	// The tiers running in this window.
	readonly running: GateTier[];
	runGate(tier: GateTier): void;
}

export interface GroveRoots {
	rootFor(document: vscode.TextDocument): Promise<GroveRoot | undefined>;
	rootForFolder(folder: string): Promise<GroveRoot | undefined>;
	readonly onDidBuild: vscode.Event<GroveRoot>;
	readonly onDidGate: vscode.Event<GroveRoot>;
	readonly onDidDrop: vscode.Event<GroveRoot>;
}

// One root for each `@Cultivar - Ecosystem` that an open file or a folder of the
// window sits in: that of the `@Grove - Primary`, and that of each `@Work Grove` nested in it.
export class RootKeeper implements GroveRoots, vscode.Disposable {
	private readonly made = new Map<string, Promise<LiveRoot | undefined>>();
	private readonly live = new Set<LiveRoot>();
	private readonly sources = new Map<string, string | undefined>();
	private disposed = false;
	private readonly buildEmitter = new vscode.EventEmitter<GroveRoot>();
	private readonly gateEmitter = new vscode.EventEmitter<GroveRoot>();
	private readonly dropEmitter = new vscode.EventEmitter<GroveRoot>();
	private readonly disposables: vscode.Disposable[];
	readonly onDidBuild = this.buildEmitter.event;
	readonly onDidGate = this.gateEmitter.event;
	readonly onDidDrop = this.dropEmitter.event;

	constructor(private readonly logger: IdeExtensionLogger) {
		this.disposables = [
			this.buildEmitter,
			this.gateEmitter,
			this.dropEmitter,
			// The recursive filesystem watcher on Windows silently drops events
			// for paths past ~260 chars (MAX_PATH) — a real fraction of the deep
			// `Subconcepts/Cultivar/Instances/` tree, more so inside a `@Work Grove`. Editor saves are the
			// primary change source, and `onDidSaveTextDocument` is an editor
			// event with no such limit; the FS watcher stays for external
			// changes (git, scripts) where it does fire.
			vscode.workspace.onDidSaveTextDocument((document) => this.noteSave(document)),
			vscode.workspace.onDidCloseTextDocument(({ uri }) => {
				if (uri.scheme === "file") this.release(uri.fsPath);
			}),
			vscode.workspace.onDidChangeWorkspaceFolders(({ added, removed }) => {
				for (const { uri } of removed) {
					if (uri.scheme === "file") this.release(path.join(uri.fsPath, ".git"));
				}
				this.openFolders(added);
			}),
		];
		this.openFolders(vscode.workspace.workspaceFolders ?? []);
	}

	private openFolders(folders: readonly vscode.WorkspaceFolder[]): void {
		for (const { uri } of folders) {
			if (uri.scheme === "file") void this.rootForFolder(uri.fsPath);
		}
	}

	async rootFor(document: vscode.TextDocument): Promise<GroveRoot | undefined> {
		if (document.isClosed || document.uri.scheme !== "file") {
			return undefined;
		}
		// The same tab can stay open while a worktree or its collection disappears.
		return this.rootForPath(document.uri.fsPath);
	}

	// Start in this folder by naming a child. The child need not exist.
	rootForFolder(folder: string): Promise<GroveRoot | undefined> {
		return this.rootForPath(path.join(folder, ".git"));
	}

	private async rootForPath(fsPath: string): Promise<LiveRoot | undefined> {
		if (!this.sources.has(fsPath)) this.sources.set(fsPath, undefined);
		const groveFolderRoot = await findGroveFolderRoot(fsPath);
		if (this.disposed || !this.sources.has(fsPath)) return undefined;
		if (groveFolderRoot === undefined) {
			this.release(fsPath);
			return undefined;
		}
		this.sources.set(fsPath, groveFolderRoot);
		const root = await this.ensure(groveFolderRoot);
		return root === undefined || root.dropped || !this.sources.has(fsPath) ? undefined : root;
	}

	// A workspace folder and several tabs can share a root. Keep polling
	// until the last of them closes, even if the folder itself still exists.
	private release(fsPath: string): void {
		const folder = this.sources.get(fsPath);
		this.sources.delete(fsPath);
		if (folder === undefined || [...this.sources.values()].includes(folder)) return;
		for (const root of this.live) {
			if (root.discovery.groveFolderRoot === folder) this.drop(root);
		}
	}

	private ensure(groveFolderRoot: string): Promise<LiveRoot | undefined> {
		const existing = this.made.get(groveFolderRoot);
		if (existing !== undefined) {
			return existing;
		}
		const made = this.make(groveFolderRoot);
		this.made.set(groveFolderRoot, made);
		void made.then((root) => {
			if (root === undefined) {
				this.made.delete(groveFolderRoot);
			}
		});
		return made;
	}

	private async make(groveFolderRoot: string): Promise<LiveRoot | undefined> {
		const discovery = await discoverCultivar(groveFolderRoot);
		if (this.disposed || discovery === undefined || ![...this.sources.values()].includes(groveFolderRoot)) {
			return undefined;
		}
		const root = new LiveRoot(discovery, {
			logger: this.logger,
			onBuilt: (built) => this.buildEmitter.fire(built),
			onGate: (gated) => this.gateEmitter.fire(gated),
			onGone: (gone) => this.drop(gone),
		});
		this.live.add(root);
		const cultivarSummary = Array.from(discovery.cultivarRoots.keys()).join(",");
		this.logger.log(`[root] made ${discovery.groveFolderRoot}, ` + "each `@Cultivar`: " + `${cultivarSummary}; first build kicked off.`);
		return root;
	}

	private noteSave(document: vscode.TextDocument): void {
		const file = document.uri.fsPath;
		const name = path.basename(file);
		const namedFile = name.endsWith(".mdai") || (name.endsWith(".json") && name.includes(" "));
		for (const root of this.live) {
			const relative = path.relative(root.discovery.groveFolderRoot, file);
			if ((relative === name && namedFile) || relative.startsWith("Artifacts" + path.sep) || isInCultivarTree(file, root.discovery)) {
				root.trigger(document.uri, { source: "save" });
			}
		}
	}

	// A removed `@Work Grove` takes its index, watcher and diagnostics with it, so
	// nothing is left reading or watching a folder that is gone.
	private drop(root: LiveRoot): void {
		if (root.dropped) {
			return;
		}
		root.dispose();
		this.live.delete(root);
		this.made.delete(root.discovery.groveFolderRoot);
		this.logger.log(`[root] dropped ${root.discovery.groveFolderRoot}`);
		this.dropEmitter.fire(root);
	}

	dispose(): void {
		this.disposed = true;
		for (const root of this.live) {
			root.dispose();
		}
		this.live.clear();
		this.sources.clear();
		this.made.clear();
		for (const d of this.disposables) {
			d.dispose();
		}
	}
}

class LiveRoot implements GroveRoot, vscode.Disposable {
	readonly index = new ConceptIndex();
	readonly lifecycle: BuildLifecycle<ProbePayload>;
	results: GateResults = {};
	dropped = false;
	private readonly gates: Record<GateTier, BuildLifecycle<GatePayload>>;
	private pending: NodeJS.Timeout | undefined;
	private poll: NodeJS.Timeout | undefined;
	private reading = false;
	private readAgain = false;
	private reportCompletion = false;
	private readError: string | undefined;
	private readonly disposables: vscode.Disposable[] = [];
	private readonly logger: IdeExtensionLogger;
	private readonly onGone: (root: LiveRoot) => void;
	private readonly onGate: (root: LiveRoot) => void;

	constructor(
		readonly discovery: CultivarDiscovery,
		{
			logger,
			onBuilt,
			onGate,
			onGone,
		}: {
			logger: IdeExtensionLogger;
			onBuilt: (root: LiveRoot) => void;
			onGate: (root: LiveRoot) => void;
			onGone: (root: LiveRoot) => void;
		},
	) {
		this.logger = logger;
		this.onGone = onGone;
		this.onGate = onGate;
		const name = path.basename(discovery.groveFolderRoot);
		this.lifecycle = new BuildLifecycle<ProbePayload>({
			build: () => runProbe(discovery.groveFolderRoot, { onDisk: true, refreshTsPaths: true }),
			logger,
			label: `probe ${name}`,
		});
		this.disposables.push(this.lifecycle);

		// One run of each `@Quality Gate - Tier` in flight at a time: a request during a
		// run queues one more, which `BuildLifecycle` holds to one.
		const gate = (tier: GateTier): BuildLifecycle<GatePayload> => {
			const label = `gate ${tier} ${name}`;
			const lifecycle = new BuildLifecycle<GatePayload>({
				build: () =>
					runQualityGate(discovery.groveFolderRoot, {
						tier,
						onStderrLine: (line) => logger.log(`[${label}] ${line}`),
					}),
				logger,
				label,
			});
			lifecycle.onDidBuild(() => {
				this.reportCompletion = true;
				void this.reloadResults();
			});
			this.disposables.push(lifecycle);
			return lifecycle;
		};
		this.gates = { fast: gate("fast"), full: gate("full") };

		// The index fills here, ahead of every feature listening to the keeper,
		// so a feature that refreshes on a build reads each
		// `@System Probe - Record` of that build. A commit may arrive without a save.
		this.lifecycle.onDidBuild(() => {
			const result = this.lifecycle.result;
			if (this.lifecycle.lastBuildError !== undefined) {
				void this.checkGone();
			}
			if (result === undefined) {
				return;
			}
			this.index.setSystemProbeRecords(result.system_probe_records);
			const collisionNote =
				this.index.collisions.length > 0 ? `, ${this.index.collisions.length} stem collision(s)` : "";
			logger.log(`[index ${name}] ${this.index.size} stems from ${result.system_probe_records.length} files, one ` + "`@System Probe - Record`" + ` each${collisionNote}`);
			for (const c of this.index.collisions) {
				const paths = c.systemProbeRecords.map((r) => r.path).join(", ");
				logger.log(`[index] COLLISION: stem "${c.stem}" shared by: ${paths}`);
			}
			onBuilt(this);
		});

		const watcher = vscode.workspace.createFileSystemWatcher(watchPattern(discovery));
		// Poll both commits and the kept results. A commit, a snapshot refresh
		// or a run from another window can leave every source file untouched.
		this.disposables.push(
			watcher,
			watcher.onDidCreate((uri) => this.trigger(uri, { source: "fs" })),
			watcher.onDidChange((uri) => this.trigger(uri, { source: "fs" })),
			watcher.onDidDelete((uri) => this.trigger(uri, { source: "fs" })),
		);

		void this.reloadResults();
		this.lifecycle.requestBuild();
	}

	get running(): GateTier[] {
		const tiers: GateTier[] = ["fast", "full"];
		return tiers.filter((tier) => this.gates[tier].building);
	}

	runGate(tier: GateTier): void {
		if (this.dropped) {
			return;
		}
		this.gates[tier].requestBuild();
		this.onGate(this);
	}

	private async reloadResults(): Promise<void> {
		if (this.dropped) return;
		if (this.reading) {
			this.readAgain = true;
			return;
		}
		this.reading = true;
		if (this.poll !== undefined) clearTimeout(this.poll);
		try {
			const next = await readResults(this.discovery.groveFolderRoot);
			if (this.dropped || this.readAgain) return;
			this.readError = undefined;
			const changed = next.version?.commit !== this.results.version?.commit
				|| next.version?.artifact_commit !== this.results.version?.artifact_commit;
			const updated = JSON.stringify(next) !== JSON.stringify(this.results);
			this.results = next;
			if (updated && next.version !== undefined) {
				const { commit, artifact_commit } = next.version;
				const label = `gate ${this.discovery.groveFolderRoot} ${commit.slice(0, 12)} artifacts ${artifact_commit?.slice(0, 12) ?? "none"}`;
				for (const finding of viewOf(next).findings) {
					this.logger.log(`[${label}] ${finding.path}:${finding.start_line ?? 1} [${finding.code}] ${finding.message}`);
				}
			}
			if (changed && next.version !== undefined) {
				this.runGate("fast");
			} else if (updated || this.reportCompletion) {
				this.onGate(this);
			}
			this.reportCompletion = false;
		} catch (error) {
			if (this.dropped || this.readAgain) return;
			const message = error instanceof Error ? error.message : String(error);
			if (message !== this.readError) {
				this.logger.log(`[gate ${this.discovery.groveFolderRoot}] No current verdict. ${message}`);
				this.readError = message;
			}
			this.results = {};
			this.onGate(this);
			await this.checkGone();
		} finally {
			this.reading = false;
			if (!this.dropped) {
				if (this.readAgain) {
					this.readAgain = false;
					void this.reloadResults();
				} else {
					this.poll = setTimeout(() => void this.reloadResults(), POLL_MS);
				}
			}
		}
	}

	trigger(uri: vscode.Uri, { source }: { source: "fs" | "save" }): void {
		if (this.dropped || WATCH_IGNORE.test(uri.fsPath)) {
			return;
		}
		this.logger.log(`[watcher] ${source}: ${path.relative(this.discovery.groveFolderRoot, uri.fsPath)}`);
		if (this.pending !== undefined) {
			clearTimeout(this.pending);
		}
		this.pending = setTimeout(() => {
			this.pending = undefined;
			void this.checkGone().then((gone) => {
				if (!gone && !this.dropped) {
					this.lifecycle.requestBuild();
				}
			});
		}, DEBOUNCE_MS);
	}

	private async checkGone(): Promise<boolean> {
		if (this.dropped) {
			return true;
		}
		if ((await discoverCultivar(this.discovery.groveFolderRoot)) !== undefined) {
			return false;
		}
		this.onGone(this);
		return true;
	}

	dispose(): void {
		this.dropped = true;
		if (this.poll !== undefined) clearTimeout(this.poll);
		if (this.pending !== undefined) {
			clearTimeout(this.pending);
			this.pending = undefined;
		}
		for (const d of this.disposables) {
			d.dispose();
		}
	}
}

// Anchored at the workspace folder that holds the root where there is one, so
// the watch of a `@Work Grove` is served from the window's own folder watch and opens
// no watch of its own inside that `@Work Grove`, which on Windows could hold the
// folder open against its removal.
function watchPattern({ groveFolderRoot }: CultivarDiscovery): vscode.RelativePattern {
	const watchGlob = `{*.mdai,* *.json,Artifacts/**,${CULTIVAR_INSTANCES_REL}/**}`;
	const folder = vscode.workspace.getWorkspaceFolder(vscode.Uri.file(groveFolderRoot));
	if (folder === undefined) {
		return new vscode.RelativePattern(vscode.Uri.file(groveFolderRoot), watchGlob);
	}
	const rel = path.relative(folder.uri.fsPath, groveFolderRoot);
	if (rel === "") {
		return new vscode.RelativePattern(folder, watchGlob);
	}
	const relGlob = rel.split(path.sep).join("/").replace(GLOB_META, (c) => `[${c}]`);
	return new vscode.RelativePattern(folder, `${relGlob}/${watchGlob}`);
}

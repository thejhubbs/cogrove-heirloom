import type { IdeExtensionLogger } from "cogrove_ide_logger_ts_module";

export interface BuildLifecycleOptions<T> {
	build: () => Promise<T>;
	logger: IdeExtensionLogger;
	label: string;
}

// Written here in place of `vscode.EventEmitter`, to keep `@CoGrove IDE Build Lifecycle Ts Module` free of `vscode.*`.
class SimpleEmitter<T> {
	private listeners = new Set<(value: T) => void>();

	readonly event = (listener: (value: T) => void): { dispose(): void } => {
		this.listeners.add(listener);
		return { dispose: () => this.listeners.delete(listener) };
	};

	fire(value: T): void {
		for (const listener of this.listeners) {
			listener(value);
		}
	}

	dispose(): void {
		this.listeners.clear();
	}
}

export class BuildLifecycle<T> {
	private inFlight: Promise<void> | undefined;
	private dirty = false;
	private currentResult: T | undefined;
	private hasFiredReady = false;
	private lastBuiltAt: Date | undefined;
	private lastError: string | undefined;

	private readonly readyEmitter = new SimpleEmitter<void>();
	readonly onReady = this.readyEmitter.event;

	private readonly buildEmitter = new SimpleEmitter<void>();
	readonly onDidBuild = this.buildEmitter.event;

	constructor(private readonly options: BuildLifecycleOptions<T>) {}

	requestBuild(): void {
		if (this.inFlight !== undefined) {
			this.dirty = true;
			return;
		}
		this.inFlight = this.runBuild().finally(() => {
			this.inFlight = undefined;
			if (this.dirty) {
				this.dirty = false;
				this.requestBuild();
			}
		});
	}

	private async runBuild(): Promise<void> {
		const t0 = Date.now();
		try {
			this.currentResult = await this.options.build();
			this.lastError = undefined;
			this.lastBuiltAt = new Date();
			this.options.logger.log(`[${this.options.label}] built in ${Date.now() - t0}ms`);
		} catch (err) {
			this.lastError = err instanceof Error ? err.message : String(err);
			this.options.logger.log(
				`[${this.options.label}] build failed: ${this.lastError}. Previous result retained.`,
			);
		}

		if (!this.hasFiredReady) {
			this.hasFiredReady = true;
			this.readyEmitter.fire();
		}
		this.buildEmitter.fire();
	}

	get building(): boolean {
		return this.inFlight !== undefined;
	}

	get ready(): boolean {
		return this.hasFiredReady;
	}

	get result(): T | undefined {
		return this.currentResult;
	}

	get lastBuild(): Date | undefined {
		return this.lastBuiltAt;
	}

	get lastBuildError(): string | undefined {
		return this.lastError;
	}

	dispose(): void {
		this.dirty = false;
		this.readyEmitter.dispose();
		this.buildEmitter.dispose();
	}
}

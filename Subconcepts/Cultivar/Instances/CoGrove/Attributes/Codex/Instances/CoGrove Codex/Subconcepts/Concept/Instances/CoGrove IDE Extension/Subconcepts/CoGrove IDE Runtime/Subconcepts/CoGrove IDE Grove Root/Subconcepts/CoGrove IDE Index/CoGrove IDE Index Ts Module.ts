import * as path from "path";
import type { SystemProbeRecord } from "system_probe_ts_module";

export interface StemCollisionSystemProbeRecord {
	path: string;
}

export interface StemCollision {
	stem: string;
	systemProbeRecords: StemCollisionSystemProbeRecord[];
}

export class ConceptIndex {
	private systemProbeRecords = new Map<string, SystemProbeRecord>();
	private stemCollisions: StemCollision[] = [];

	setSystemProbeRecords(systemProbeRecords: readonly SystemProbeRecord[]): void {
		const next = new Map<string, SystemProbeRecord>();
		const collisionMap = new Map<string, StemCollisionSystemProbeRecord[]>();
		for (const systemProbeRecord of systemProbeRecords) {
			if (systemProbeRecord.structural_error !== null) {
				continue;
			}
			// `@Asset` filenames are tool-fixed (package.json, tsconfig.json,
			// esbuild.js, ...) declared per `@Concept` in its `@Asset - Assets Table Section` — not
			// `@Concept` identity claims, so two sharing one isn't a
			// collision. Mirrors the same carve-out in `stem_collisions`
			// (concept_reference_py_module).
			if (systemProbeRecord.facet === "asset") {
				continue;
			}
			const stem = path.parse(systemProbeRecord.path).name;
			const existing = next.get(stem);
			if (existing) {
				const bucket = collisionMap.get(stem);
				if (bucket) {
					bucket.push({ path: systemProbeRecord.path });
				} else {
					collisionMap.set(stem, [
						{ path: existing.path },
						{ path: systemProbeRecord.path },
					]);
				}
				continue;
			}
			next.set(stem, systemProbeRecord);
		}
		this.systemProbeRecords = next;
		this.stemCollisions = Array.from(collisionMap.entries()).map(
			([stem, systemProbeRecords]) => ({ stem, systemProbeRecords }),
		);
	}

	get size(): number {
		return this.systemProbeRecords.size;
	}

	get collisions(): readonly StemCollision[] {
		return this.stemCollisions;
	}

	lookup(stem: string): SystemProbeRecord | undefined {
		return this.systemProbeRecords.get(stem);
	}

	allStems(): IterableIterator<string> {
		return this.systemProbeRecords.keys();
	}

	allSystemProbeRecords(): IterableIterator<SystemProbeRecord> {
		return this.systemProbeRecords.values();
	}
}

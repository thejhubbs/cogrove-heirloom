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
			// A tool fixes the filename of an `@Asset` such as package.json.
			if (systemProbeRecord.facet === "asset") {
				continue;
			}
			const stem = path.parse(systemProbeRecord.path).name;
			const collision = collisionMap.get(stem);
			if (collision) {
				collision.push({ path: systemProbeRecord.path });
				continue;
			}
			const existing = next.get(stem);
			if (existing) {
				next.delete(stem);
				collisionMap.set(stem, [{ path: existing.path }, { path: systemProbeRecord.path }]);
			} else {
				next.set(stem, systemProbeRecord);
			}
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

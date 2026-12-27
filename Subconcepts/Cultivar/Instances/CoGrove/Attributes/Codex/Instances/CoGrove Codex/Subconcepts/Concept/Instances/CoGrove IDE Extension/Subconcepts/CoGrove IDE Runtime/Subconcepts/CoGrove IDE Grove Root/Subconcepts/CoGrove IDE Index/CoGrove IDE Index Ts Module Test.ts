import { describe, expect, it } from "vitest";
import { ConceptIndex } from "cogrove_ide_index_ts_module";
import type { SystemProbeRecord } from "system_probe_ts_module";

function record(
	path: string,
	{ cultivar = null, facet = "promise_facet", structural_error = null }: Partial<SystemProbeRecord> = {},
): SystemProbeRecord {
	return {
		path, cultivar, facet, facet_chain: null, concept: null,
		concept_chain: null, concept_kind: null, parent_concept: null, mdai_file_title: null,
		definition: null, structural_error,
	};
}

describe("looking up a stem", () => {
	it("keeps every competing path out of navigation and completion until the name is unique", () => {
		const index = new ConceptIndex();
		const only = record("Book.mdai");
		const charter = record("Book Charter.mdai", { facet: "charter" });
		const other = record("Kitchen/Book Charter.mdai", { cultivar: "Kitchen" });
		const third = record("Kitchen/Shelf/Book Charter.mdai", { cultivar: "Kitchen" });
		for (const claims of [[charter, other], [other, charter], [other, third, charter], [third, other]]) {
			index.setSystemProbeRecords([only, ...claims]);
			expect(index.lookup("Book Charter")).toBeUndefined();
			expect(index.collisions).toHaveLength(1);
			expect(index.collisions[0].stem).toBe("Book Charter");
			expect(index.collisions[0].systemProbeRecords.map((r) => r.path).sort()).toEqual(
				claims.map((r) => r.path).sort(),
			);
			expect(index.size).toBe(1);
			expect([...index.allStems()]).toEqual(["Book"]);
			expect([...index.allSystemProbeRecords()]).toEqual([only]);
		}
		index.setSystemProbeRecords([only, charter]);
		expect(index.lookup("Book Charter")).toBe(charter);
		expect(index.collisions).toEqual([]);
	});

	it("skips tool filenames and malformed records", () => {
		const index = new ConceptIndex();
		const book = record("Book.mdai");
		index.setSystemProbeRecords([
			book, record("Other/Book.mdai", { structural_error: "invalid" }),
			record("package.json", { facet: "asset" }),
			record("Tool/package.json", { facet: "asset", cultivar: "Tool" }),
		]);
		expect(index.lookup("Book")).toBe(book);
		expect(index.lookup("package")).toBeUndefined();
		expect(index.collisions).toEqual([]);
	});
});

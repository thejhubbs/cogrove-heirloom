import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "fs";
import { tmpdir } from "os";
import { join } from "path";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { discoverCultivar, findGroveFolderRoot, isInCultivarTree } from "cultivar_ts_module";

// A `@Grove - Primary` `@Folder` with a `@Work Grove` nested at `.worktrees/alpha/`, as
// planting lays one out, plus a folder that holds no `@Cultivar - Ecosystem` at all.
let base: string;
let grove: string;
let workGrove: string;
let outside: string;

function touch(filePath: string, { text = "# Stub\n" }: { text?: string } = {}): string {
	mkdirSync(join(filePath, ".."), { recursive: true });
	writeFileSync(filePath, text);
	return filePath;
}

beforeAll(() => {
	base = mkdtempSync(join(tmpdir(), "cultivar-ts-module-"));
	grove = join(base, "grove");
	workGrove = join(grove, ".worktrees", "alpha");
	outside = join(base, "outside");
	for (const root of [grove, workGrove]) {
		mkdirSync(join(root, "Subconcepts", "Cultivar", "Instances", "Peer"), { recursive: true });
	}
	mkdirSync(outside, { recursive: true });
});

afterAll(() => {
	rmSync(base, { recursive: true, force: true });
});

describe("findGroveFolderRoot", () => {
	it("finds the `@Grove` for a file in its `@Cultivar - Ecosystem`", async () => {
		const file = touch(join(grove, "Subconcepts", "Cultivar", "Instances", "Peer", "Deep", "Concept.mdai"));
		expect(await findGroveFolderRoot(file)).toBe(grove);
	});

	it("finds the `@Grove` for a file beside its `@Cultivar - Ecosystem`", async () => {
		const file = touch(join(grove, "Module Probe Cache Output.mdai"));
		expect(await findGroveFolderRoot(file)).toBe(grove);
	});

	it("finds the nearest root for a file in a nested `@Work Grove`", async () => {
		const inEcosystem = touch(join(workGrove, "Subconcepts", "Cultivar", "Instances", "Peer", "Concept.mdai"));
		const beside = touch(join(workGrove, "README.mdai"));
		expect(await findGroveFolderRoot(inEcosystem)).toBe(workGrove);
		expect(await findGroveFolderRoot(beside)).toBe(workGrove);
	});

	it("keeps the serving copy readable before it takes the move", async () => {
		const earlier = join(base, "earlier");
		touch(join(earlier, "py_entry.py"));
		const file = touch(join(earlier, "Cultivar", "Instances", "Peer", "Concept.mdai"));
		expect(await findGroveFolderRoot(file)).toBe(earlier);
		const discovery = await discoverCultivar(earlier);
		expect(discovery?.instancesRelative).toBe("Cultivar/Instances");
		expect(isInCultivarTree(file, discovery!)).toBe(true);
	});

	it("never treats Subconcepts as another application", async () => {
		expect(await discoverCultivar(join(grove, "Subconcepts"))).toBeUndefined();
	});

	it("finds no root for a file in no `@Cultivar - Ecosystem`", async () => {
		const file = touch(join(outside, "Loose.mdai"));
		expect(await findGroveFolderRoot(file)).toBeUndefined();
	});

	it("finds no root for a file whose folder is gone", async () => {
		const removed = join(grove, ".worktrees", "removed", "Subconcepts", "Cultivar", "Instances", "Peer", "Concept.mdai");
		expect(await findGroveFolderRoot(removed)).toBeUndefined();
	});
});

describe("discoverCultivar", () => {
	it("lists each `@Cultivar` of a root's `@Cultivar - Ecosystem`", async () => {
		const discovery = await discoverCultivar(workGrove);
		expect(discovery?.groveFolderRoot).toBe(workGrove);
		expect(Array.from(discovery?.cultivarRoots.keys() ?? [])).toEqual(["Peer"]);
	});

	it("refuses a folder with no `@Cultivar - Ecosystem`", async () => {
		expect(await discoverCultivar(outside)).toBeUndefined();
	});
});

describe("isInCultivarTree", () => {
	it("claims a path under the root's `Subconcepts/Cultivar/Instances/` folder", () => {
		expect(isInCultivarTree(join(grove, "Subconcepts", "Cultivar", "Instances", "Peer", "A.mdai"), { groveFolderRoot: grove })).toBe(true);
	});

	it("leaves other subfolders of the application alone", () => {
		for (const file of ["Subconcepts/Other/Instances/A.mdai", "Subconcepts/Cultivar/Instances2/A.mdai", "README.md"]) {
			expect(isInCultivarTree(join(grove, file), { groveFolderRoot: grove })).toBe(false);
		}
	});

	it("leaves the path of a nested `@Work Grove` to the `@Work Grove`", () => {
		const file = join(workGrove, "Subconcepts", "Cultivar", "Instances", "Peer", "A.mdai");
		expect(isInCultivarTree(file, { groveFolderRoot: grove })).toBe(false);
		expect(isInCultivarTree(file, { groveFolderRoot: workGrove })).toBe(true);
	});
});

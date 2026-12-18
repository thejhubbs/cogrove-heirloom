import { readFileSync } from "fs";
import { dirname, resolve } from "path";
import { fileURLToPath } from "url";
import { describe, expect, it } from "vitest";
import { splitLines } from "mdai_file_ts_module";
import {
	collectMdaiHeadingPathsFromText,
	extractMdaiHeadingBodyText,
	findMdaiHeadingByPath,
	mdaiHeadingAddress,
	listMdaiHeadingsByPrefix,
	MdaiAmbiguousAddressError,
	type MdaiHeadingNode,
} from "mdai_heading_ts_module";

// Shared with `Mdai File Py Module Test`. The index of each `@Mdai Heading` is
// 0-based into the same line split Python's str.splitlines uses.
const FIXTURE_PATH = resolve(
	dirname(fileURLToPath(import.meta.url)),
	"../../../../Mdai Parse Fixture.json",
);

interface FixtureMdaiHeadingNode {
	level: number;
	mdai_heading: string;
	line: number;
	mdai_heading_body_text: string | null;
	mdai_headings: FixtureMdaiHeadingNode[];
}

interface FixtureCase {
	name: string;
	text: string;
	mdai_file_title: string | null;
	definition: string | null;
	mdai_body_sections: FixtureMdaiHeadingNode[];
}

interface FixtureFile {
	cases: FixtureCase[];
}

function viewMdaiHeadingNode(node: MdaiHeadingNode, { lines }: { lines: string[] }): FixtureMdaiHeadingNode {
	return {
		level: node.level,
		mdai_heading: node.mdaiHeading,
		line: node.line,
		mdai_heading_body_text: extractMdaiHeadingBodyText(lines, { mdaiHeadingBodyStart: node.line + 1, linesEnd: lines.length }),
		mdai_headings: node.children.map((child) => viewMdaiHeadingNode(child, { lines })),
	};
}

const payload = JSON.parse(readFileSync(FIXTURE_PATH, "utf8")) as FixtureFile;

describe("shared mdai parse fixture", () => {
	for (const item of payload.cases) {
		it(item.name, () => {
			const lines = splitLines(item.text);
			const mdaiBodySections = collectMdaiHeadingPathsFromText(item.text).map((node) =>
				viewMdaiHeadingNode(node, { lines }),
			);
			expect(mdaiBodySections).toEqual(item.mdai_body_sections);
		});
	}

	it("resolves H2 then H4 through the skipped level", () => {
		const skipped = payload.cases.find(
			(item) => item.name === "skipped level",
		);
		expect(skipped).toBeDefined();
		if (skipped === undefined) {
			return;
		}
		const tree = collectMdaiHeadingPathsFromText(skipped.text);
		const hit = findMdaiHeadingByPath(tree, { pathSegments: ["Body", "Fourth"] });
		expect(hit).toMatchObject({
			mdaiHeading: "Fourth",
			line: skipped.mdai_body_sections[0].mdai_headings[0].line,
		});
		expect(hit?.failedSegment).toBeUndefined();
	});
});

describe("each mdai heading of an mdai fence", () => {
	const text = [
		"# Known", // 0
		"",
		"---",
		"",
		"## Format", // 4
		"",
		"```mdai", // 6
		"# [ title ]",
		"",
		"---",
		"",
		"## Slot", // 11
		"",
		"fill",
		"",
		"### Deeper", // 15
		"```",
		"",
		"---",
		"",
		"## Plain", // 20
		"",
		"```",
		"## Hidden",
		"```",
		"",
	].join("\n");
	const tree = collectMdaiHeadingPathsFromText(text);

	it("reaches a fenced mdai heading through the one that holds the fence", () => {
		expect(
			findMdaiHeadingByPath(tree, { pathSegments: ["Format", "Slot"] }),
		).toMatchObject({ mdaiHeading: "Slot", line: 11 });
		expect(
			findMdaiHeadingByPath(tree, { pathSegments: ["Format", "Slot", "Deeper"] }),
		).toMatchObject({ mdaiHeading: "Deeper", line: 15 });
		expect(
			listMdaiHeadingsByPrefix(tree, { pathPrefix: ["Format"] }).map(
				(node) => node.mdaiHeading,
			),
		).toEqual(["Slot"]);
	});

	it("keeps a fenced mdai heading out of the tree's own children", () => {
		expect(tree.map((node) => node.mdaiHeading)).toEqual(["Format", "Plain"]);
		expect(tree[0].children).toEqual([]);
		expect(findMdaiHeadingByPath(tree, { pathSegments: ["Slot"] })?.line).toBe(-1);
	});

	it("reads a fence with no mdai tag as text", () => {
		expect(tree[1].fenced).toEqual([]);
		expect(
			findMdaiHeadingByPath(tree, { pathSegments: ["Plain", "Hidden"] })
				?.failedSegment,
		).toBe(1);
	});
});

describe("an mdai heading that holds a `@Concept Reference`", () => {
	const text = [
		"# Known", // 0
		"",
		"---",
		"",
		"## Body", // 4
		"",
		"### `@Coloring Book`", // 6
		"",
		"whole",
		"",
		"### Ground with `@Coloring Book`", // 10
		"",
		"inside",
		"",
		"### `--facet`", // 14
		"",
	].join("\n");
	const tree = collectMdaiHeadingPathsFromText(text);

	it("is reached with the marking taken off", () => {
		expect(
			findMdaiHeadingByPath(tree, { pathSegments: ["Body", "Coloring Book"] }),
		).toMatchObject({ line: 6 });
		expect(
			findMdaiHeadingByPath(tree, {
				pathSegments: ["Body", "ground with coloring book"],
			}),
		).toMatchObject({ line: 10 });
	});

	it("keeps backticked text that is no concept reference", () => {
		expect(
			findMdaiHeadingByPath(tree, { pathSegments: ["Body", "--facet"] })?.line,
		).toBe(-1);
		expect(mdaiHeadingAddress("`--facet`")).toBe("`--facet`");
	});

	it("is offered to completion by its address", () => {
		expect(
			listMdaiHeadingsByPrefix(tree, { pathPrefix: ["Body"] }).map((node) =>
				mdaiHeadingAddress(node.mdaiHeading),
			),
		).toEqual(["Coloring Book", "Ground with Coloring Book", "`--facet`"]);
	});
});

describe("a heading path that matches two `@Mdai Heading`s", () => {
	// `@Concept Reference Standard - Resolution`: siblings that match the same
	// segment make it ambiguous, rather than resolving to the first.
	const tree = collectMdaiHeadingPathsFromText(
		"# Alpha\n\n---\n\n## Body\n\n### `@Same`\n\none\n\n#### Inner\n\n### same\n\ntwo\n",
	);

	it("is refused by findMdaiHeadingByPath", () => {
		expect(() => findMdaiHeadingByPath(tree, { pathSegments: ["Body", "Same"] })).toThrow(
			MdaiAmbiguousAddressError,
		);
		expect(() =>
			findMdaiHeadingByPath(tree, { pathSegments: ["Body", "Same", "Inner"] }),
		).toThrow(MdaiAmbiguousAddressError);
	});

	it("is refused by listMdaiHeadingsByPrefix", () => {
		expect(() => listMdaiHeadingsByPrefix(tree, { pathPrefix: ["Body", "Same"] })).toThrow(
			MdaiAmbiguousAddressError,
		);
	});

	it("leaves a prefix that stops above the ambiguity listed", () => {
		expect(
			listMdaiHeadingsByPrefix(tree, { pathPrefix: ["Body"] }).map((node) => node.mdaiHeading),
		).toEqual(["`@Same`", "same"]);
	});
});

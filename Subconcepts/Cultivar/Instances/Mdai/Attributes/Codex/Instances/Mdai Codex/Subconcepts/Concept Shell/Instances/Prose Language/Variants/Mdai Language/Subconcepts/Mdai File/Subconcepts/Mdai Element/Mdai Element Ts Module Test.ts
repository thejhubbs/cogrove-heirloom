import { describe, expect, it } from "vitest";
import { fencedBlockSpans, scanMdaiElements, scanMdaiHeadingToken, stepFence } from "mdai_element_ts_module";

describe("stepFence", () => {
	it("opens on three or more backticks", () => {
		expect(stepFence("```", { openRun: 0 })).toBe(3);
		expect(stepFence("````mdai", { openRun: 0 })).toBe(4);
		expect(stepFence("``", { openRun: 0 })).toBe(0);
		expect(stepFence("text ```", { openRun: 0 })).toBe(0);
	});

	it("closes only on a bare run at least as long", () => {
		expect(stepFence("````", { openRun: 4 })).toBe(0);
		expect(stepFence("`````  ", { openRun: 4 })).toBe(0);
		expect(stepFence("```", { openRun: 4 })).toBe(4);
		expect(stepFence("````mdai", { openRun: 4 })).toBe(4);
		expect(stepFence("## Heading", { openRun: 3 })).toBe(3);
	});
});

describe("fencedBlockSpans", () => {
	it("keeps a shorter fence inside the longer one that holds it", () => {
		const text = "````\n```\n## x\n```\n````\n## Real\n";
		const spans = fencedBlockSpans(text);
		expect(spans).toHaveLength(1);
		const [start, end] = spans[0];
		expect(text.slice(start, end)).toBe("````\n```\n## x\n```\n````");
	});

	it("ends a closed fence at the closing line", () => {
		const text = "```\n# x\n```\n## Real\n";
		const spans = fencedBlockSpans(text);
		expect(spans).toHaveLength(1);
		const [start, end] = spans[0];
		expect(text.slice(start, end)).toBe("```\n# x\n```");
		expect(text.slice(end)).toBe("\n## Real\n");
	});

	it("runs an unterminated fence through the end of the text", () => {
		const text = "before\n```\n## nope\n";
		const spans = fencedBlockSpans(text);
		expect(spans).toHaveLength(1);
		const [start, end] = spans[0];
		expect(text.slice(start, end)).toBe("```\n## nope\n");
	});
});

describe("scanMdaiHeadingToken", () => {
	it("reads one to six hashes as an `@Mdai Heading`", () => {
		expect(scanMdaiHeadingToken("# Title")).toEqual({ level: 1, mdaiHeading: "Title" });
		expect(scanMdaiHeadingToken("###### Deep")).toEqual({ level: 6, mdaiHeading: "Deep" });
	});

	it("reads seven or more hashes as text", () => {
		expect(scanMdaiHeadingToken("####### Seven")).toBeNull();
		expect(scanMdaiHeadingToken("######## Eight")).toBeNull();
	});
});

describe("scanMdaiElements", () => {
	it("reads an indented dash line as text", () => {
		const tokens = scanMdaiElements(["text", "", "   ---", "", "## Next"]);
		expect(tokens.map((token) => token.kind)).toEqual(["text", "mdai-heading"]);
	});

	it("keeps an H7 line in its text run", () => {
		const tokens = scanMdaiElements(["## A", "text", "####### deep", "more"]);
		expect(tokens.map((token) => token.kind)).toEqual(["mdai-heading", "text"]);
	});
});

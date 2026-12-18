import { describe, expect, it } from "vitest";
import { isBlank, prepareText, splitLines } from "mdai_file_ts_module";

describe("splitLines", () => {
	it("drops a leading byte-order mark and ends a line at each newline form", () => {
		expect(splitLines("\uFEFFa\r\nb\rc\n")).toEqual(["a", "b", "c"]);
	});

	it("opens no empty last line at a final newline", () => {
		expect(splitLines("a\n")).toEqual(["a"]);
		expect(splitLines("a\n\n")).toEqual(["a", ""]);
		expect(splitLines("")).toEqual([]);
	});

	it("splits what prepareText gives", () => {
		expect(prepareText("a\r\nb")).toBe("a\nb");
	});
});

describe("isBlank", () => {
	it("holds for a line of spaces alone", () => {
		expect(isBlank("  ")).toBe(true);
		expect(isBlank(" a")).toBe(false);
	});
});

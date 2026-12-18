import { readFileSync } from "fs";
import { dirname, resolve } from "path";
import { fileURLToPath } from "url";
import { describe, expect, it } from "vitest";
import { liftMdai } from "mdai_preamble_ts_module";

// Shared with `Mdai File Py Module Test`.
const FIXTURE_PATH = resolve(
	dirname(fileURLToPath(import.meta.url)),
	"../../../../Mdai Parse Fixture.json",
);

interface FixtureCase {
	name: string;
	text: string;
	mdai_file_title: string | null;
	definition: string | null;
}

const payload = JSON.parse(readFileSync(FIXTURE_PATH, "utf8")) as { cases: FixtureCase[] };

describe("shared mdai parse fixture", () => {
	for (const item of payload.cases) {
		it(item.name, () => {
			const lifted = liftMdai(item.text);
			expect(lifted.mdaiFileTitle).toBe(item.mdai_file_title);
			expect(lifted.definition).toBe(item.definition);
		});
	}
});

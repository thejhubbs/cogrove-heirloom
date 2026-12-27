import { expect, it, vi } from "vitest";
import { registerHover } from "cogrove_ide_hover_ts_module";
import { ConceptIndex } from "cogrove_ide_index_ts_module";
import type { GroveRoots } from "cogrove_ide_grove_root_ts_module";
import type { SystemProbeRecord } from "system_probe_ts_module";

const register = vi.hoisted(() => vi.fn());
vi.mock("vscode", () => ({
	languages: { registerHoverProvider: register },
	Range: class { contains() { return true; } },
	MarkdownString: class { appendText(text: string) { return text; } },
	Hover: class { constructor(readonly contents: string) {} },
}));

it("shows the competing paths at the reference and stays quiet for an unknown name", async () => {
	const index = new ConceptIndex();
	const root = { lifecycle: { ready: true }, index };
	registerHover({ rootFor: async () => root } as unknown as GroveRoots);
	const hover = register.mock.calls[0][1];
	const document = { getText: () => "`@Book - Recipes`", positionAt: (offset: number) => offset };
	expect(await hover.provideHover(document, 2)).toBeUndefined();

	const paths = ["Book.mdai", "Kitchen/Book/Book.mdai"];
	index.setSystemProbeRecords(paths.map((path) => ({ path, structural_error: null }) as SystemProbeRecord));
	const result = await hover.provideHover(document, 2);
	expect(result.contents.split("\n").slice(1)).toEqual(paths);
});

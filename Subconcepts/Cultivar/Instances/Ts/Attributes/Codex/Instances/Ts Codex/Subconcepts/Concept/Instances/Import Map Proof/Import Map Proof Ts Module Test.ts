import { describe, expect, it } from "vitest";
import { greet } from "import_map_proof_ts_module";

describe("greet", () => {
  it("resolves through the import map alias", () => {
    expect(greet("Ts Gate")).toBe("Hello from Import Map Proof, Ts Gate!");
  });
});

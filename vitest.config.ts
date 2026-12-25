import { defineConfig } from "vitest/config";
import { readFileSync, existsSync } from "fs";
import { resolve, dirname } from "path";
import { fileURLToPath } from "url";

const GROVE_FOLDER_ROOT = dirname(fileURLToPath(import.meta.url));
const PATHS_PATH = resolve(GROVE_FOLDER_ROOT, ".cache/tsconfig.paths.json");

function loadAliases(): Record<string, string> {
  if (!existsSync(PATHS_PATH)) return {};
  let raw: { compilerOptions?: { paths?: Record<string, unknown> } };
  try {
    raw = JSON.parse(readFileSync(PATHS_PATH, "utf-8"));
  } catch (error) {
    throw new Error(
      `.cache/tsconfig.paths.json is not valid JSON. Refresh it with \`pycli system_probe_py_script --on-disk --refresh-ts-paths\`. ${(error as Error).message}`,
    );
  }
  const paths = raw.compilerOptions?.paths ?? {};
  const aliases: Record<string, string> = {};
  for (const [name, entries] of Object.entries(paths)) {
    const grovePath = Array.isArray(entries) ? entries[0] : undefined;
    if (typeof grovePath !== "string") continue;
    aliases[name] = resolve(dirname(PATHS_PATH), grovePath);
  }
  return aliases;
}

export default defineConfig({
  define: {
    PYCLI_LAUNCHER: JSON.stringify(readFileSync(resolve(GROVE_FOLDER_ROOT, "pycli_launcher.py"), "utf8")),
  },
  resolve: {
    alias: loadAliases(),
  },
  test: {
    include: [
      "Subconcepts/Cultivar/Instances/**/* Ts Module Test.ts",
    ],
    exclude: ["**/node_modules/**", "**/dist/**"],
    passWithNoTests: true,
  },
});

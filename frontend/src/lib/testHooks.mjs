// For a test that runs modules the way the Vite build does: resolves their extensionless imports and gives them `import.meta.env`,
// neither of which plain `node` does. Import it before the module under test.

import { registerHooks } from "node:module";

registerHooks({
  resolve(specifier, context, nextResolve) {
    const local = specifier.startsWith("./") || specifier.startsWith("../") || specifier.startsWith("@/");
    if (!local || /\.(ts|mjs|js|json)$/.test(specifier) || !context.parentURL?.includes("/src/")) return nextResolve(specifier, context);
    const target = specifier.startsWith("@/") ? new URL(`../${specifier.slice(2)}`, import.meta.url).href : specifier;
    return nextResolve(`${target}.ts`, context);
  },
  load(url, context, nextLoad) {
    const loaded = nextLoad(url, context);
    if (!url.includes("/src/") || !url.endsWith(".ts")) return loaded;
    return { ...loaded, source: String(loaded.source).replaceAll("import.meta.env", "({})") };
  },
});

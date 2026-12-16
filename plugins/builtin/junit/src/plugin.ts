import type { Plugin, Reporter } from "@quokkify/ci-plugin-api";
import { collectViaPython, CollectorError, MISSING_WARNING, type JUnitInput } from "./bridge.js";
import { renderConsole, renderJson, renderMarkdown, renderOutputs } from "./render.js";
import type { JUnitSummary } from "./summary.js";

const kind = "junit.summary/v1";

function reporter(id: string, render: (data: JUnitSummary) => string): Reporter {
  return { type: "reporter", id, accepts: kind, render: result => render(result.payload as JUnitSummary) };
}

export function junitPlugin(input: JUnitInput): Plugin {
  return {
    id: "junit", apiMajor: 1, version: "0.1.0",
    capabilities: [
      {
        type: "command", path: "junit summary", produces: kind,
        async execute() {
          try {
            const payload = await collectViaPython(input);
            return { ok: true, kind, payload, warnings: payload.files === "0" ? [MISSING_WARNING] : [] };
          } catch (error) {
            if (!(error instanceof CollectorError)) throw error;
            return { ok: false, code: error.code, message: error.message };
          }
        },
      },
      reporter("json", renderJson),
      reporter("console", renderConsole),
      reporter("github.outputs", renderOutputs),
      reporter("github.summary", renderMarkdown),
    ],
  };
}

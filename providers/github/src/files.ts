import { appendFile } from "node:fs/promises";

export async function appendReport(
  destinations: { output?: string; summary?: string },
  outputs: string,
  markdown: string,
): Promise<void> {
  if (destinations.output) await appendFile(destinations.output, outputs, "utf8");
  if (destinations.summary) await appendFile(destinations.summary, markdown, "utf8");
  else process.stdout.write("GITHUB_STEP_SUMMARY is not set; numeric outputs were still computed.\n");
}

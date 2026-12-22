import { Command, CommanderError, Option } from "commander";
import { register, run } from "@quokkify/ci-core";
import { decisionCommands } from "@quokkify/ci-plugin-decisions";
import { junitEnvironment, junitPlugin } from "@quokkify/ci-plugin-junit";
import { appendReport } from "@quokkify/ci-provider-github";
import { addDecisions } from "./decisions.js";
import { gate } from "./gate.js";
import { versionLine } from "./version.js";

interface Options {
  format: "console" | "json" | "github";
  paths?: string;
  failOnMissing?: boolean;
}

async function summary(options: Options): Promise<void> {
  const input = {
    workspace: process.env.GITHUB_WORKSPACE ?? process.cwd(),
    env: {
      ...junitEnvironment(process.env),
      JUNIT_PATHS: options.paths ?? process.env.JUNIT_PATHS,
      FAIL_ON_MISSING: options.failOnMissing ? "true" : process.env.FAIL_ON_MISSING,
    },
  };
  const registry = register([junitPlugin(input)]);
  const ids = options.format === "github" ? ["github.outputs", "github.summary"] : [options.format];
  const result = await run({
    command: "junit summary", input: undefined, reporters: ids.map(id => ({ id, required: true })),
  }, registry);
  process.exitCode = result.exitCode;
  if (!result.outcome.ok) {
    console.error(result.outcome.message);
    return;
  }
  if (result.failedReporters.length) {
    console.error("Could not render JUnit results");
    return;
  }
  for (const warning of result.outcome.warnings ?? []) console.error(warning);
  if (options.format === "github") {
    await appendReport(
      { output: process.env.GITHUB_OUTPUT, summary: process.env.GITHUB_STEP_SUMMARY },
      result.outputs.get("github.outputs")!, result.outputs.get("github.summary")!,
    );
  } else {
    process.stdout.write(result.outputs.get(options.format)!);
  }
}

const cli = new Command().name("ci-kit-preview").exitOverride()
  // Keeps --version a root option: after a command it is a usage error, as in Python.
  .enablePositionalOptions()
  .option("--version", "Print the version, build commit and SHA-256 of this file")
  .on("option:version", () => {
    console.log(versionLine(new URL(import.meta.url)));
    throw new CommanderError(0, "commander.version", "version displayed");
  })
  .configureOutput({ writeErr: () => {} });
cli.command("junit").command("summary")
  .description("Aggregate JUnit XML reports in the current workspace")
  .addOption(new Option("--format <format>").choices(["console", "json", "github"]).default("console"))
  .option("--paths <patterns>", "Newline-separated workspace-relative patterns")
  .option("--fail-on-missing", "Reject empty matches")
  .action(summary);
addDecisions(cli, decisionCommands);
cli.command("gate")
  .description("Decide whether the validation jobs passed")
  .requiredOption("--enabled <json>", "Enabled modules, a JSON array")
  .requiredOption("--needs <json>", "The needs context of the gate job")
  .option("--jobs-file <path>", "Jobs of the run, from the GitHub API")
  .requiredOption("--ref <ref>", "Toolkit ref of the runbook links")
  .option("--summary <path>", "Append the table to this file")
  .option("--plan-codes <json>", "Error codes of a failed plan", "[]")
  .option("--template-commits <json>", "Template commit of each module", "{}")
  .action(gate);

try {
  await cli.parseAsync();
} catch (error) {
  if (error instanceof CommanderError) {
    process.exitCode = error.exitCode === 0 ? 0 : 2;
    if (process.exitCode) console.error("Invalid arguments. See --help");
  } else {
    console.error("Could not complete the command");
    process.exitCode = 1;
  }
}

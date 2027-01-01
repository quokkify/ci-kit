import { Option, type Command } from "commander";
import { register, run } from "@quokkify/ci-core";
import { decisionPlugin, type DecisionCommand, type Options } from "@quokkify/ci-plugin-decisions";

async function decide(decision: DecisionCommand, options: Options): Promise<void> {
  // One plugin per run: every decision plugin names its reporter "json".
  const registry = register([decisionPlugin(decision)]);
  const result = await run({ command: decision.name, input: options, reporters: [{ id: "json", required: true }] }, registry);
  process.exitCode = result.exitCode;
  if (!result.outcome.ok) {
    console.error(result.outcome.message);
  } else if (result.failedReporters.length) {
    console.error("Could not complete the command");
  } else {
    process.stdout.write(result.outputs.get("json")!);
  }
}

export function addDecisions(cli: Command, commands: readonly DecisionCommand[]): void {
  for (const decision of commands) {
    const command = cli.command(decision.name)
      .description(decision.description)
      .addOption(new Option("--format <format>").choices(["json"]).default("json"));
    for (const spec of decision.options) {
      const option = new Option(spec.flags, spec.description);
      if (spec.default !== undefined) option.default(spec.default);
      if (spec.required) option.makeOptionMandatory();
      command.addOption(option);
    }
    command.action((options: Options) => decide(decision, options));
  }
}

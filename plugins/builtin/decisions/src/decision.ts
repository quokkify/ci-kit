import type { Plugin } from "@quokkify/ci-plugin-api";

export type Json = null | boolean | number | string | readonly Json[] | { readonly [key: string]: Json };
export type Options = Readonly<Record<string, string | boolean | undefined>>;

export interface Decision {
  readonly value: Json;
  readonly failed?: boolean;
}

export interface OptionSpec {
  readonly flags: string;
  readonly description: string;
  readonly default?: string;
  readonly required?: boolean;
}

export interface DecisionCommand {
  readonly name: string;
  readonly description: string;
  /** The host adds --format itself. */
  readonly options: readonly OptionSpec[];
  decide(options: Options): Decision;
}

export class DecisionError extends Error {
  constructor(message: string, readonly code: 1 | 2 = 1) {
    super(message);
    this.name = "DecisionError";
  }
}

/** Same bytes as Python's json.dumps(value, separators=(",", ":")) for strings, booleans, null and integers. */
export function compactJson(value: Json): string {
  return JSON.stringify(value).replace(/[\u007f-\uffff]/g,
    unit => `\\u${unit.charCodeAt(0).toString(16).padStart(4, "0")}`);
}

export function decisionPlugin(command: DecisionCommand): Plugin {
  const kind = `${command.name}/v1`;
  return {
    id: command.name,
    version: "0.1.0",
    apiMajor: 1,
    capabilities: [
      {
        type: "command",
        path: command.name,
        produces: kind,
        async execute(input) {
          try {
            const { value, failed } = command.decide(input as Options);
            return { ok: true, kind, payload: value, failed };
          } catch (error) {
            if (!(error instanceof DecisionError)) throw error;
            return { ok: false, code: error.code, message: error.message };
          }
        },
      },
      { type: "reporter", id: "json", accepts: kind, render: result => `${compactJson(result.payload as Json)}\n` },
    ],
  };
}

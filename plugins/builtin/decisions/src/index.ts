import type { DecisionCommand } from "./decision.js";
import { javaBuildTool } from "./java-build-tool.js";
import { prContract } from "./pr-contract.js";

export * from "./decision.js";
export { javaBuildTool };

export const decisionCommands: readonly DecisionCommand[] = [
  javaBuildTool,
  prContract,
];

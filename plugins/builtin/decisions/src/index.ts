import type { DecisionCommand } from "./decision.js";
import { javaBuildTool } from "./java-build-tool.js";

export * from "./decision.js";
export { javaBuildTool };

export const decisionCommands: readonly DecisionCommand[] = [
  javaBuildTool,
];

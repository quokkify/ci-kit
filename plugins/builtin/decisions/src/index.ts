import type { DecisionCommand } from "./decision.js";
import { javaBuildTool } from "./java-build-tool.js";
import { nodePackageManager } from "./node-package-manager.js";

export * from "./decision.js";
export { javaBuildTool };

export const decisionCommands: readonly DecisionCommand[] = [
  javaBuildTool,
  nodePackageManager,
];

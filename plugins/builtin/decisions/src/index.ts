import { codeqlLanguages } from "./codeql-languages.js";
import type { DecisionCommand } from "./decision.js";
import { javaBuildTool } from "./java-build-tool.js";
import { nodePackageManager } from "./node-package-manager.js";
import { prContract } from "./pr-contract.js";

export * from "./decision.js";
export * from "./gate.js";
export { codeqlLanguages, javaBuildTool };

export const decisionCommands: readonly DecisionCommand[] = [
  codeqlLanguages,
  javaBuildTool,
  nodePackageManager,
  prContract,
];

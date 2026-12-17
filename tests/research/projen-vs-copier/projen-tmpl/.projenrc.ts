import { Project, SampleFile, TextFile } from "projen";
import { GitHub, GithubWorkflow as Workflow } from "projen/lib/github";
import type * as workflows from "projen/lib/github/workflows-model";

const version = process.env.TMPL_VERSION!;
const refV1 = "a1234567890abcdefa1234567890abcdefa12345 # v1.0.0";
const refV2 = "b4567890abcdefb4567890abcdefb4567890abcdef # v1.1.0";
const ref = version === "v2" ? refV2 : refV1;

const validate = {
  permissions: {} as Record<string, never>,
  uses: `quokkify/kit/.github/workflows/validate.yml@${ref}`,
};
const jobs: Record<string, workflows.Job | workflows.JobCallingReusableWorkflow> = {
  validate,
};
if (version === "v2") {
  jobs.lint = {
    name: "Lint",
    permissions: {},
    runsOn: ["ubuntu-latest"],
    steps: [
      { uses: "actions/checkout@v5" },
      { run: "echo linting" },
    ],
  };
}

const project = new Project({ name: "consumer" });
const gh = new GitHub(project, {});

const ci = new Workflow(gh, "ci");
ci.on({ push: { branches: ["main"] }, pullRequest: {} });
ci.addJobs(jobs);

new TextFile(project, ".github/renovate.json", {
  readonly: true,
  lines: [
    `{`,
    `  "$schema": "https://docs.renovatebot.com/renovate-schema.json",`,
    `  "extends": ["local>quokkify/renovate-presets", "${version === "v2" ? "quokkifyPreset2" : "quokkifyPreset1"}"]`,
    `}`,
  ],
});

new SampleFile(project, "README.md", {
  contents: "# consumer\nScaffolded by ci-kit (projen), template v1.\n"
    + (version === "v2" ? "Updated note: see CONTRIBUTING.\n" : "")
    + "\nAdditional project-owned paragraph.\n",
});

project.synth();

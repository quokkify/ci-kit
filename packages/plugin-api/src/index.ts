export interface Plugin {
  readonly id: string;
  readonly version: string;
  readonly apiMajor: 1;
  readonly capabilities: readonly (Command | Reporter)[];
}

export interface Command {
  readonly type: 'command';
  readonly path: string;
  /** Versioned payload identifier shared with compatible reporters. */
  readonly produces: string;
  execute(input: unknown): Promise<Outcome>;
}

export interface Reporter {
  readonly type: 'reporter';
  readonly id: string;
  readonly accepts: string;
  render(result: Readonly<Success>): string;
}

export type Outcome = Success | Failure;

export interface Success {
  readonly ok: true;
  readonly kind: string;
  /** Plain data only. The host snapshots and freezes it before reporting. */
  readonly payload: unknown;
  readonly warnings?: readonly string[];
  /** The command ran and its check failed: reports are rendered, the exit code is 1. */
  readonly failed?: boolean;
}

export interface Failure {
  readonly ok: false;
  readonly code: 1 | 2;
  readonly message: string;
}

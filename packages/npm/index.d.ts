export type ResultName = "verified" | "undone" | "needs_attention" | "blocked" | "waiting";

export interface Line {
  kind: "saved" | "ran" | "check" | "undo";
  label: string;
  ok: boolean;
  detail: string;
  seconds: number;
  output_sha256: string | null;
}

export interface Result {
  schema: "kavryn.result/v1";
  /** Only "verified" means the action worked. */
  result: ResultName;
  action: string;
  target: string;
  reason: string;
  id: string | null;
  lines: Line[];
  /** Path of the signed receipt, relative to the project. */
  receipt: string | null;
  /** What the failed steps printed. Empty if `record_output` is off. */
  output: string;
  /** What to do now, for example how to try again after an undo. */
  next: string;
  exit_code: number;
}

export interface Run {
  id: string;
  action: string;
  target: string;
  params: Record<string, string>;
  stage: string;
  result: ResultName | null;
  reason: string;
  unresolved: boolean;
  active: boolean;
  resolved_by: string | null;
  created: number;
  receipt: string | null;
  lines: Line[];
}

export interface Options {
  /** A folder inside the project that has kavryn.toml. */
  cwd?: string;
  /** Extra environment variables. */
  env?: Record<string, string>;
  /** Path of the kavryn program, if it is not on PATH. */
  program?: string;
}

export interface ReceiptCheck {
  valid: boolean;
  reason: string;
  keyId?: string;
  content?: Record<string, unknown>;
}

export class KavrynError extends Error {}
export class KavrynNotInstalledError extends KavrynError {}

/** Perform a declared action. Resolves for every result, including failures. */
export function run(
  action: string,
  params?: Record<string, string>,
  options?: Options,
): Promise<Result>;

/** List recent runs in this project, unresolved ones first. */
export function status(options?: Options): Promise<Run[]>;

/** Check a receipt's signature without the kavryn program. */
export function verifyReceipt(
  receipt: string | object,
  options?: { expectedKey?: string },
): ReceiptCheck;

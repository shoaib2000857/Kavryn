import { spawn } from "node:child_process";
import { createHash, createPublicKey, verify } from "node:crypto";

const RECEIPT_SCHEMA = "kavryn.receipt/v2";

export class KavrynError extends Error {
  name = "KavrynError";
}

export class KavrynNotInstalledError extends KavrynError {
  name = "KavrynNotInstalledError";
}

/** Perform a declared action. Resolves for every result, including failures. */
export async function run(action, params = {}, options = {}) {
  if (typeof action !== "string" || !/^[a-z][a-z0-9_-]*$/.test(action)) {
    throw new KavrynError(`not a valid action name: ${action}`);
  }
  const args = ["run", action, "--json"];
  for (const [name, value] of Object.entries(params)) {
    if (!/^[a-z][a-z0-9_]*$/.test(name)) throw new KavrynError(`not a valid parameter name: ${name}`);
    args.push(`--${name}=${value}`);
  }
  return expectSchema(await call(args, options), "kavryn.result/v1");
}

/** List recent runs in this project, unresolved ones first. */
export async function status(options = {}) {
  return expectSchema(await call(["status", "--json"], options), "kavryn.status/v1").runs;
}

/**
 * Check a receipt's signature without the kavryn program. This shows that the
 * receipt was not altered, not that its signer was honest.
 */
export function verifyReceipt(receipt, { expectedKey } = {}) {
  let envelope = receipt;
  if (typeof receipt === "string") {
    try {
      envelope = JSON.parse(receipt);
    } catch {
      return { valid: false, reason: "the receipt is not JSON" };
    }
  }
  if (envelope?.schema !== RECEIPT_SCHEMA || typeof envelope.payload !== "string") {
    return { valid: false, reason: "this is not a Kavryn v2 receipt" };
  }
  if (typeof envelope.signature !== "string" || typeof envelope.public_key !== "string") {
    return { valid: false, reason: "the receipt is not signed" };
  }
  try {
    const raw = Buffer.from(envelope.public_key, "base64");
    const key = createPublicKey({
      key: { kty: "OKP", crv: "Ed25519", x: raw.toString("base64url") },
      format: "jwk",
    });
    const signed = Buffer.from(`${RECEIPT_SCHEMA}\n${envelope.payload}`, "utf8");
    if (!verify(null, signed, key, Buffer.from(envelope.signature, "base64"))) {
      return { valid: false, reason: "the receipt was changed after it was signed" };
    }
    const keyId = createHash("sha256").update(raw).digest("hex").slice(0, 16);
    if (expectedKey !== undefined && keyId !== expectedKey) {
      return { valid: false, reason: `signed by a different key (${keyId})`, keyId };
    }
    return { valid: true, reason: "signature is valid", keyId, content: JSON.parse(envelope.payload) };
  } catch {
    return { valid: false, reason: "the receipt's signature is malformed" };
  }
}

function call(args, { cwd, env, program = "kavryn" } = {}) {
  return new Promise((resolve, reject) => {
    const child = spawn(program, args, {
      cwd,
      env: env ? { ...process.env, ...env } : process.env,
      stdio: ["ignore", "pipe", "pipe"],
      windowsHide: true,
    });
    const out = [];
    const err = [];
    child.stdout.on("data", (chunk) => out.push(chunk));
    child.stderr.on("data", (chunk) => err.push(chunk));
    child.on("error", (cause) => {
      const missing = cause.code === "ENOENT";
      reject(
        missing
          ? new KavrynNotInstalledError(
              "The kavryn program was not found, or cwd does not exist. Install it with: pipx install kavryn",
              { cause },
            )
          : new KavrynError(`could not start kavryn: ${cause.message}`, { cause }),
      );
    });
    child.on("close", (code) => {
      try {
        resolve(JSON.parse(Buffer.concat(out).toString("utf8")));
      } catch {
        const detail = Buffer.concat(err).toString("utf8").trim();
        reject(new KavrynError(detail || `kavryn stopped with code ${code} and no result`));
      }
    });
  });
}

function expectSchema(data, schema) {
  if (data?.schema !== schema) {
    throw new KavrynError(`unexpected answer from kavryn (wanted ${schema}). Update kavryn`);
  }
  return data;
}

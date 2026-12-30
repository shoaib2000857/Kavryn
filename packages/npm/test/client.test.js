import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { after, before, test } from "node:test";

import { KavrynError, KavrynNotInstalledError, run, status, verifyReceipt } from "../index.js";

// These tests use the real program. Set KAVRYN_PROGRAM if it is not on PATH.
const program = process.env.KAVRYN_PROGRAM ?? "kavryn";
let cwd;
let options;

before(() => {
  cwd = mkdtempSync(join(tmpdir(), "kavryn-npm-"));
  const node = JSON.stringify(process.execPath);
  const command = (code) => `[${node}, "-e", ${JSON.stringify(code)}, "{value}"]`;
  const plain = (code) => `[${node}, "-e", ${JSON.stringify(code)}]`;
  writeFileSync(join(cwd, "db.txt"), "original");
  writeFileSync(
    join(cwd, "kavryn.toml"),
    `version = 1
[actions.change]
target = "db:test"
capture = { files = ["db.txt"] }
run = ${command("fs.writeFileSync('db.txt', process.argv[1])")}
params.value = { pattern = "[a-z ]+" }
[[actions.change.check]]
name = "is good"
command = ${plain("process.exit(fs.readFileSync('db.txt', 'utf8') === 'good one' ? 0 : 1)")}
`,
  );
  const home = join(cwd, "home");
  const print = execFileSync(program, ["trust", "--print"], { cwd, encoding: "utf8" });
  options = { cwd, program, env: { KAVRYN_HOME: home, KAVRYN_TRUST: print.trim() } };
});

after(() => rmSync(cwd, { recursive: true, force: true }));

test("a verified run resolves, and its receipt verifies offline", async () => {
  const result = await run("change", { value: "good one" }, options);
  assert.equal(result.result, "verified");
  const receipt = readFileSync(join(cwd, result.receipt), "utf8");
  const found = verifyReceipt(receipt);
  assert.equal(found.valid, true);
  assert.equal(found.content.result, "verified");
  assert.equal(verifyReceipt(receipt, { expectedKey: found.keyId }).valid, true);
  assert.equal(verifyReceipt(receipt, { expectedKey: "0" }).valid, false);
  assert.equal(verifyReceipt(receipt.replace("db:test", "db:prod")).valid, false);
});

test("a failed check resolves as undone and restores the file", async () => {
  const previous = readFileSync(join(cwd, "db.txt"), "utf8");
  const result = await run("change", { value: "bad" }, options);
  assert.equal(result.result, "undone");
  assert.equal(readFileSync(join(cwd, "db.txt"), "utf8"), previous);
  assert.equal((await status(options))[0].id, result.id);
});

test("bad parameters are blocked, not run", async () => {
  assert.equal((await run("change", { value: "NO" }, options)).result, "blocked");
  await assert.rejects(run("--help", {}, options), KavrynError);
  await assert.rejects(run("change", { "x y": "1" }, options), KavrynError);
});

test("a missing program explains how to install it", async () => {
  const missing = run("change", {}, { ...options, program: "no-such-kavryn" });
  await assert.rejects(missing, KavrynNotInstalledError);
});

test("junk is never a valid receipt", () => {
  for (const junk of ["", "{}", "null", {}, { schema: "kavryn.receipt/v2", payload: "{}" }]) {
    assert.equal(verifyReceipt(junk).valid, false);
  }
});

# kavryn for JavaScript

A small client for [Kavryn](https://github.com/shoaib2000857/Kavryn): declared actions that save the current state, run, check the real result, and undo themselves if a check fails.

It calls the `kavryn` program, so install that first:

```sh
pipx install kavryn
npm install kavryn
```

```js
import { run, status, verifyReceipt } from "kavryn";

const result = await run("migrate", { revision: "head" });

if (result.result !== "verified") {
  console.error(result.result, result.reason);
}
```

`run` resolves for every result, so always look at `result.result`:

| Result | Meaning |
|---|---|
| `verified` | It ran and the declared checks passed |
| `undone` | It did not work, and the undo was checked |
| `needs_attention` | The real state is uncertain |
| `blocked` | It did not run |
| `waiting` | A person must approve it first |

`status()` lists recent runs. `verifyReceipt(textOrObject, { expectedKey })` checks a receipt's signature without the program. A valid signature shows that the receipt was not altered. It does not show that its signer was honest.

Requires Node.js 20 or later. Actions are declared in `kavryn.toml`; see the [configuration guide](https://github.com/shoaib2000857/Kavryn/blob/main/docs/CONFIG.md).

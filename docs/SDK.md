# Python SDK

Use this when your agent calls Python functions instead of a shell.

```python
import kavryn


def read(ctx):
    return crm.get(ctx.args["contact_id"]).email


@kavryn.action(
    target="crm:contacts",
    capture=read,
    check=lambda ctx: read(ctx) == ctx.args["email"],
    undo=lambda ctx: crm.update(ctx.args["contact_id"], email=ctx.before),
    undo_check=lambda ctx: read(ctx) == ctx.before,
)
def update_contact(contact_id: str, email: str) -> None:
    crm.update(contact_id, email=email)


try:
    update_contact("c-42", "new@example.com")
except kavryn.Undone as problem:
    print("It did not work, and was put back:", problem.outcome.reason)
```

The call returns only if the result was verified. Otherwise it raises:

| Exception | Meaning |
|---|---|
| `kavryn.Undone` | It did not work, and the undo was checked |
| `kavryn.NeedsAttention` | The real state is uncertain |
| `kavryn.Blocked` | It did not run, or a person must approve it first |

All three are `kavryn.NotVerified`. `problem.outcome` has the full record, and `problem.__cause__` has your function's own exception.

## Rules

- `capture`, `undo` and the checks receive a context with `args`, `before` (what `capture` returned) and `result`.
- A check must return exactly `True`. One that forgets to return anything fails.
- Pass several checks as a dictionary: `check={"email saved": f, "owner kept": g}`.
- Without an `undo`, each call needs `kavryn approve`, unless you set `approval="never"`.
- **`timeout` can't stop a Python function.** If it overruns, you get `NeedsAttention` and no undo, because the function may still be working. For a hard limit, use a command in `kavryn.toml`.
- `async` functions aren't supported. Call a normal one with `asyncio.to_thread`.
- If the process dies partway, the target stays blocked. The saved value was in memory, so fix it by hand and run `kavryn recover <id> --mark-resolved`.

Records go in `.kavryn/` in the project, or under `root=`. They hold a hash of the arguments, not the arguments, and only the type of any exception.

## The engine

`kavryn.engine` has the lower-level parts: typed actions, a broker, a transaction coordinator, an audit chain and a SQLite journal. The [cyber-defense example](../examples/cyber-defense/README.md) uses them directly. They may change between 0.x releases.

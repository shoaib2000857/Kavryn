# Security

## Reporting a problem

Please don't put exploit details in a public issue. Open an issue that asks for a private contact, without the details. *A private reporting address has not been set up yet.*

## What Kavryn protects against

Mistakes: an agent that runs a risky command too early, believes a misleading success message, leaves a half-finished change, or stops before the work passes its checks.

## What it does not protect against

- **A hostile agent or program running as you.** It can call things indirectly, edit `.kavryn/`, or read the signing key.
- **Wrong or weak checks.** `VERIFIED` means that the checks you wrote passed.
- **Changes to files your scripts load.** `kavryn trust` covers `kavryn.toml` and the project files its commands name, and nothing further.
- **Network or file access by your commands.** Kavryn does not restrict either. `network = true` is a label.
- **Deleted history.** Signatures reveal an altered receipt, not a missing one.

Use a sandbox, separate credentials and least privilege for those.

## What it relies on

- Commands come only from `kavryn.toml`, run without a shell, and are blocked until a person approves that exact version.
- Agent-supplied values must match a declared pattern and fill one whole argument. On Windows, characters that batch files would reinterpret are refused.
- `trust`, `approve`, `drill`, `uninstall` and `recover --mark-resolved` need a person at a terminal, and the hooks stop agents from calling them.
- Receipts are signed with an Ed25519 key in your user config folder. A valid signature shows that the receipt was not altered, not that its signer was honest.
- Kavryn sends nothing anywhere. Only your own commands and HTTP checks use the network.

`.kavryn/` can contain database dumps and command output. Treat it as private.

## The cyber-defense example

`examples/cyber-defense` must only be used on systems you own or are explicitly authorised to test, in isolated ranges, or with synthetic data.

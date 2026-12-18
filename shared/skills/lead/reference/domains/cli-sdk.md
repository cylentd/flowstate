# Domain pack: cli-sdk

Read with [proof.md](../proof.md) when the repo's `flowstate.json` lists `"cli-sdk"` in `domains`: command-line tools and libraries other projects import.

## Day-one requirements

- **A public contract.** List supported flags, defaults, exit codes, output formats and exported APIs. Name the versioning and deprecation policy.
- **Consumer fixtures.** Keep a script or sample client from the last supported release. Run it outside the source checkout.

## Evidence rows (added to proof.md)

| Change type | Evidence |
|---|---|
| **Flag or command** | Capture arguments, stdout, stderr and exit code for the default, an explicit flag and invalid input. Compare with the help text and saved fixtures. |
| **Public API** | Diff exports and signatures against the last release. Run the unchanged client fixture and justify the version bump under the project's SemVer policy. |
| **Paths or packaging** | Install the built artifact in a clean environment on each supported platform. Invoke the installed command or import the package from a path with spaces. Record untested platforms under `Not checked:`. |
| **Deprecation** | Run the old and replacement forms side by side. Show the warning, equivalent results and documented removal version. For removal, show the notice from the earlier release and the migration example. |

## Brief lines

- "Run the installed artifact from outside the checkout. Record its version and resolved path."
- "Keep the old consumer fixture unchanged. Explain each intentional output difference."

## Review traps

- A warning on stdout that breaks a script reading JSON.
- A new required argument on an exported function that still has the same name.
- A package that finds its data files only when launched from the repo root.

## Reference shelves

Pass 1-2 matching shelf paths in a disposable worker's brief on demand. Never inline full shelves into Lead prompts.

- `~/.agents/references/domains/test-strategy.md`
- `~/.agents/references/domains/architecture.md`

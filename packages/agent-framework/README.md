# Agent Framework (Standalone Package)

Portable coding and testing standards, reusable skills (`testing`, `test-plan`), POM guidance, project instruction generation (`app/generate.py`, `app/setup.py`), and optional board tooling (`app/board.py`).

Agent Framework has **zero dependency on Flowstate or any running orchestrator**. A project or fresh developer machine can install it selectively via manifest profiles (`--profile framework-only`) and roll back cleanly with `uninstall`.

## Quick start

```powershell
# Preview what framework-only installs into a home directory (writes nothing)
python packages/agent-framework/install.py plan --profile framework-only --target $HOME

# Install portable standards, skills and rules without Flowstate
python packages/agent-framework/install.py install --profile framework-only --target $HOME

# Verify hashes and atomic-testing / starting-state rule discovery
python packages/agent-framework/install.py check --target $HOME

# Roll back cleanly (removes managed files, restores --adopt backups)
python packages/agent-framework/install.py uninstall --target $HOME
```

## Selective modules (ECC-style) & user overrides

Profiles live in `manifests/install-profiles.json`; modules live in `manifests/install-modules.json` (including on-demand `domain-references` installed to `.agents/references/domains/` with zero startup-token cost). Override any profile with `--with <module>` and `--without <module>`.

Keep personal or machine-specific adaptations outside the product base in `~/.flowstate/overrides/` and layer them cleanly during install:

```powershell
python packages/agent-framework/install.py install --profile framework-only --overrides-dir $HOME\.flowstate\overrides --target $HOME
```

## Project instruction generation

Generate provenance-checked `AGENTS.md` and `CLAUDE.md` files from `standards/baseline.md`:

```powershell
$env:PYTHONPATH = "packages/agent-framework"
python -m app.generate generate --config <config.json> --out <project-dir>
python -m app.setup install --config <config.json> --out <project-dir>
```

# Agent Framework (Standalone Package)

Portable engineering standards, nine on-demand domain reference shelves, project instruction generation (`app/generate.py`, `app/setup.py`), and optional markdown board tooling (`app/board.py`).

Agent Framework has zero dependency on Flowstate or any running coordinator. Install only the modules you want and roll back cleanly with `uninstall`.

## Quick start

```bash
# Preview what framework-only installs into a target home folder (writes nothing)
python packages/agent-framework/install.py plan --profile framework-only --target ~

# Install portable standards and on-demand domain shelves
python packages/agent-framework/install.py install --profile framework-only --target ~

# Verify installed file hashes
python packages/agent-framework/install.py check --target ~

# Roll back cleanly (removes managed files, restores --adopt backups)
python packages/agent-framework/install.py uninstall --target ~
```

## Selective modules and personal overrides

Profiles live in `manifests/install-profiles.json` and modules live in `manifests/install-modules.json`. Override any profile with `--with <module>` and `--without <module>`.

Keep machine-specific or personal adaptations outside the product base in `~/.flowstate/overrides/` and layer them during install:

```bash
python packages/agent-framework/install.py install --profile framework-only --overrides-dir ~/.flowstate/overrides --target ~
```

## Project instruction generation

Generate provenance-checked `AGENTS.md` and `CLAUDE.md` files from `standards/baseline.md`:

```bash
PYTHONPATH=packages/agent-framework python -m app.generate generate --config <config.json> --out <project-dir>
PYTHONPATH=packages/agent-framework python -m app.setup install --config <config.json> --out <project-dir>
```

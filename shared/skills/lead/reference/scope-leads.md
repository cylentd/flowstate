# Scopes: a second Lead in one repo (Lead section 11)

A repo declares each scope (paths, its own `vision` and `todo`) in `<repo>/flowstate.json`; the file's shape and the rules for keys, paths and `exclude` are in [scopes.md](../scopes.md). In short:

- **Lead** writes only inside its `paths`. A change outside them is a section 5 request. Before landing, `git diff --stat origin/main...HEAD` must list only its own paths.
- **Repo Lead** owns everything else and never dispatches work inside a declared scope; it files a request to the scope key.

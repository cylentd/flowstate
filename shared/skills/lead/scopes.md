# Scopes: a second Lead in one repo

Detail for SKILL.md section 11. A repo declares each scope in `<repo>/flowstate.json` (older repos may still have `conductor-scopes.json`; readers fall back to it until migrated):

```json
{"scopes": {"loft-rumble": {"paths": ["game/prototypes/loft-rumble/**"],
  "vision": "game/prototypes/loft-rumble/VISION.md",
  "todo": "game/prototypes/loft-rumble/TODO.md", "title": "Loft Rumble"}}}
```

A key must not equal another repo's folder name or key. `vision` and `todo` must sit inside `paths`: the scope's own vision and board, which every section of SKILL.md uses in place of the repo's `VISION.md` and `TODO.md`. An entry that leaves the repo folder, or is malformed, is ignored. An optional `exclude` list carves globs out of `paths` for another scope (one owner per file). Host start steps: the adapter.

- **Lead** writes only inside its `paths`. A change outside them is a request to the other repo (SKILL.md section 5): `add --repo <repo> --from <key>`. Before landing, `git diff --stat origin/main...HEAD` must list only its own paths; anything else goes to the repo Lead.
- **Repo Lead** owns everything else. It never dispatches work inside a declared scope; it files a request to the scope key.
- Both land with the same land script; parallel branches follow SKILL.md section 2.

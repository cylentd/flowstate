# Mutation runs: match the land gate's scope

Purpose: how to scope a mutation run so it scores what the land gate scores and stays fast.

Last verified: 2026-10-09 (Owner flagged mis-scoped, slow past runs).

- To raise a mutation score, run `mutate.py --gate --max-total N` (changed lines versus origin/main, as the gate scores). Never `--files` on whole modules: it mutates old lines the gate never scores.
- Give the repo a `mutate.tests_for` map so each module runs only its own test files.
- Exclude slow layers in `mutate.test_command` (for example `-m "not golden"`). Without it the name search pulls golden and app tests into every mutant.
- Before any mutation-heavy dispatch, check `.testing.json` has `tests_for`. Frozen test files cannot take new tests, so map a builder's new test files in when it creates them.

Why: Owner, 2026-10-09: "make sure the mutate is scoped correctly and efficient. We had issues where it wasn't". In staff-demo M1 one survivor-killing run took about 2 h, and week.py mutants ran 12 test files including golden.

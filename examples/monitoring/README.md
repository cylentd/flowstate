# A frozen test change from review to landing

Flowstate’s development team records changes to tests that have already landed. During one such change, a reviewer caught a test fixture that left Python modules loaded after the test ended. The author fixed the fixture and kept the existing permission-denied checks. The change landed on Flowstate's development branch.

| Review event | What happened |
| --- | --- |
| 04:39:23 UTC · Review failed | The reviewer started a fresh Python process. A module the process could not import before the fixture ran was still available afterward. A later test could silently use code from the wrong checkout. |
| Author revised the fixture | The fixture now restores the previous module cache. The author added regression cases for a module absent from the cache and for one already in memory. The commit disclosed the fixture change and identified the existing assertions it preserved. |
| 04:44:35 UTC · Review passed | The reviewer verified that both starting states were restored and both permission-denied outcomes still passed. |

**Time between verdicts** · 5 minutes, 12 seconds

**Who owned the decision?** The expected behavior was already settled. The author's job was to explain the test change in Git. The reviewer's job was to verify it against the diff. The repository accepted that disclosure and review without requiring a person to type an approval for each test edit.

Historical example from the Flowstate development repository, 2026-12-04. The timestamps come from its recorded review verdicts. The public release includes a [runnable landing example](../../tests/test_story.py) for trying the review and landing checks locally.

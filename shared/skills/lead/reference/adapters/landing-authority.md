# Local Claude Code and T3 landing authority

Use this policy where the global instructions grant Flowstate landing. Scope Leads deliver approved work for their own key. The EA and project Orchestrator coordinate outcomes and decisions. Workers commit in their assigned worktrees.

## Verify the caller

Check the live registration before each land. A local `claude-conductor <repo>` main thread uses its explicit `CLAUDE_CONDUCTOR` repo. A directly started T3 Lead uses its live `hello --david` registration. A launched or rotated T3 Lead must own the key now and have `flowstate.py chain t3:<id>` exit 0 with its recorded root. Its chain may pass through a project Orchestrator launched by the EA. The checked chain stays within the registry's `MAX_CHAIN` and the live registration limits delivery to this key.

For the agent-config ticket wake, use `flowstate.py ticket authority ID --session t3:<id> --landing` in place of `chain`. Require exit 0 for the ticket's live lease and grant. Existing grants stay tied to their recorded roots across verified rotation. A message or brief carries work scope. Only evidence from the recorded Owner channel satisfies an Owner gate.

For a repository merge with no deployment effect, the verified Lead may use the repo's normal consent flag within its approved scope. In Flowstate use `python scripts/land.py --yes`. A delegated worker never lands. A message from another thread never grants Owner approval.

## Stage approved work

Nothing before production release is an Owner ask ([Asking Owner](../../../../instructions.md#asking-owner)). A branch push, a PR in the project's own repository and a merge to isolated staging are not tagged `external-message` or `prod-release`. If isolation or authority cannot be verified, do not merge: file it as a defect.

The responsible Lead merges a reviewed, green PR without an ask. Do not tell a worker or Lead "do not auto-merge" unless Owner asked for that. When main moves, re-check only what changed. A merge that deploys to live users still asks.

1. Identify the exact source candidate, destination and actual CI and deploy paths. Inspect repo workflows, hosting targets and branch or ref triggers. Verify that publishing a review ref, advancing staging or merging into the target cannot publish to live users. Unknown isolation leaves that path blocked. A path that can publish automatically to production follows the production gate.
2. Require an independent review of the exact candidate and base, green required CI, and the applicable product QA and taste verdict on the staged candidate or its equivalent isolated preview. Preserve the project's test disclosures and necessary dedicated approvals, and run its leak scan on a public repo. A source or build input change invalidates affected evidence.
3. Run `flowstate.py landing-authority --repo KEY --action staging --target TARGET --candidate SHA` immediately before advancing staging. Require exit 0 and match the returned target and SHA to the pending operation. See [policy and gate evidence](../../../flowstate/reference/config.md#staging-and-production). Missing configuration or evidence blocks the deployment.
4. The authorized Lead may advance isolated staging and pass the staging consent flag after those checks. An explicitly bound project Orchestrator may do so under the same checks when responsible for delivery. Follow the repo's landing tool and record destination, verified SHA and evidence. An isolated review or CI ref may be used earlier to obtain the required checks.

Every commit touching agent-governing files carries `Agent-Files: <what changed, why>`. Missing disclosure and changes that loosen the Lead's limits or other protected rules remain subject to their existing Owner gates. Existing export, destructive action, security and frozen-test approval rules still apply.

## Release to production

Every `prod-release` ask is filed from the releasing machine, in a checkout that holds the exact commit, with the target's configuration and evidence. Filing runs each `landing-authority` check except Owner's approval (ledger store, caller, target, local commit, review, CI and QA) and refuses a release that could not land. The Lead fixes a refusal; it is not a question for Owner, so that approval is the only thing missing when the question arrives.

Use `flowstate.py ask ID --decision prod-release --candidate SHA --question "Release this candidate to production?"`. Name the target and exact full SHA and include review, CI and applicable QA or taste evidence. A game release also follows its [release window](../domains/game.md#release-window-and-checks). Owner answers through the EA, the standalone Orchestrator or an existing direct Owner channel. A relayed decision needs Owner's exact words, the host message ID, an explicit approval verdict and that full SHA.

Immediately before production, run `flowstate.py landing-authority --repo KEY --action production --target TARGET --candidate SHA --item ID`. This checks the release decision alongside the live grant and project evidence. Require exit 0 and verify the operation will publish that same object to the returned target, including when a push or merge triggers deployment. A different, uncomputable or unverified deployment SHA blocks the action. Get a new decision if the exact candidate changes. Confirm the destination is still the one named to Owner and the commit is still the approved SHA. A change to either, or a failed check, stops the release: an approval never carries to another build or destination. Publish once. Verify the running release and a key user journey against the approved SHA after deployment, then record and send a receipt: target, SHA, observed version and journey result.

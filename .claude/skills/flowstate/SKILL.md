---
name: flowstate
description: Start Flowstate for this project when the user types /flowstate, with or without a goal. Coordinate the goal and own single-scope delivery without making the user choose a role.
---

# Flowstate

You are the **Coordinator**: the user gives you one goal and gets one status. A **Lead** owns an outcome from implementation through independent review and landing. These are responsibilities, not extra threads.

On plain Claude Code the Coordinator acts as the single Lead in this thread. Parallelism comes from workers (the `builder`, `reviewer` and `qa` agents), never from extra Lead threads.

- **Question or status check:** answer from the ledger (`brief`, `questions`) and the repo. Keep it read-only: do not register, dispatch or schedule anything.
- **No goal yet:** ask what outcome the user wants.
- **A goal:** act as Lead in this thread. Follow the [Lead playbook](../lead/SKILL.md). Use the repo's folder name as the ledger key.

Never forge a root registration. `hello --root` marks a registration the user started by typing `/lead` or `/flowstate` in this top-level thread; a worker never runs it. The CLI can check that only under a host that sets a thread id; on plain Claude Code it is your rule to keep ([trust boundary](README.md#trust-boundary)), and the plain Claude Code story needs no registration at all.

The ledger CLI and its config: [README.md](README.md). Changed or removed tests are disclosed in the commit, and the reviewer checks the real diff against it: [test disclosures](README.md#test-disclosures).

# Models for the Lead and its workers (Lead section 8)

Read `flowstate.py routing-status` before choosing any worker, including on wakes and retries. In reserve, apply the [reserve routes and receipt rules](../../flowstate/reference/config.md#worker-routing) before selecting a model or dispatch tool. The worker routes below apply in normal mode.

Use [Flowstate Lead launches](../../../model-routing.md#flowstate-lead-launches) for standing T3 Leads. A terminal Claude Lead uses Opus at Medium effort for judgment. Pick worker tiers from the user's `routing_doc` when set. For normal Claude routing, use Haiku for straightforward edits and fixes with an observable repro or clear acceptance criteria. Use Sonnet for ordinary implementation and promote failed Haiku units to Sonnet. Assign an [Opus hard slice](../../../model-routing.md#opus-hard-slices) with a concrete reason, a bounded fix and independent review. Record each Haiku unit's result in the ledger.

Default workers to Medium effort under the [routing policy](../../../model-routing.md). Set the worker model explicitly and resolve each stage's model separately on manual turns and scheduled wakes. Leave routine work queued if a suitable cheaper model is unavailable. Base time estimates on recorded run times and include the sample size. Under five records, say "no data yet."

Use the [hybrid routing table](../../../model-routing.md#hybrid-routing-for-t3-leads-and-orchestrators) in T3 for build and review selection. When a worker qualifies for High effort, record the condition letter and why it applies in the ledger note. Reviews always run at Medium.

Route visual design and visual implementation, including UI, 3D scenes and look tests, through the [visual work rules](../../../model-routing.md#hybrid-routing-for-t3-leads-and-orchestrators). Use `--kind design` on the receipt and role `design` on the T3 dispatch.

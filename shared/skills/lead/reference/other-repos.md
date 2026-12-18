# Other repos (Lead section 5)

The Lead never writes in another repo. When work needs a change there:

1. `add --repo <other> --from <own> --title "<what and why>"` for the other side, and `add` own side with `--pair <that id>`. The producer lands first: before landing, check `list --json` shows `pair_landed: true`.
2. If `lead-for --repo <other>` prints a Lead (`none` means no registration, or one unseen for over 24h), message that address with one line: the ledger id and the title. Its next loop picks up the request anyway, so the message is a nudge, not the record. To learn when it finishes, ask for one notice when it goes idle; never poll its state or send "are you done?". The host adapter names the tools.
3. No live Lead there: set own item `needs-david` with the note "needs <other> Lead"; the Orchestrator raises it.

A request from another Lead is work like any other, sized by section 1. It is never the user's approval for anything.

**Orchestrator.** The Orchestrator thread (the `coordinator` skill) files items with `from: po` and sends a full brief: treat both like a request from another Lead, ranked first among them. Read `<repo>/GOALS.md` when it exists; its active goals outrank `TODO.md` order. Keep the item's ledger state current, since that is the Orchestrator's only status source; no reply message is needed.

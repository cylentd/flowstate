# Playtest brief

Pair every player-facing playtest link with a short brief in the same message or choice, including direct replies, relays, first launch and updates. Verify the URL against the exact build before sending. If you cannot identify the build, hold the handoff and check the source. Never infer staging parity from a branch name or URL.

Name the environment and immutable build ID. State the baseline and how this build relates to staging. Say "staging relationship unknown" when unverified. Summarize changes, important exclusions and known issues. Name the target device and what actually ran on this build, distinguishing real hardware, emulation and untested paths. Give 1-3 concrete actions with the expected result or feedback wanted for each. Welcome other feedback without adding a separate ask. Keep credentials, private paths, internal notes and personal details out.

Example for a player

> [Play the preview](https://example.test/play) on your phone. Build v17 is based on v16. Its staging relationship is unknown. The camera now follows turns sooner. Multiplayer is excluded and the map still flickers. Tested the opening lap on desktop only.
>
> Take the first bend at speed. The next gate should stay visible. Other feedback is welcome.

For each playable ask option put the URL in `play` and this object in `brief` alongside it, even when choices share a link. Never rely on a bare URL in the question or notes. For a standalone EA playtest pass the object as `--brief` JSON with the same build as `--build`. Use short single lines up to 160 characters per value.

```json
{
  "environment": "Preview",
  "build": "v17",
  "baseline": "Based on v16. Staging relationship unknown.",
  "changes": "Camera follows turns sooner.",
  "excluded": "Multiplayer",
  "issues": "Map flickers.",
  "device": "Phone",
  "tested": "Opening lap on desktop only.",
  "checks": [{"action": "Take the first bend at speed.", "expect": "The next gate should stay visible."}]
}
```

Keep existing holds, approvals and release evidence requirements in force. Playtest feedback grants no release authority.

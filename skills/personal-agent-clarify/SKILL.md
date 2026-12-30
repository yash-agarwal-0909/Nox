---
name: personal-agent-clarify
description: Collect an explicit human answer for a saved blocker or report a structured blocker from a managed worker.
---

An interactive session can use `$HOME/.local/bin/personal-agent clarification ID` to show the recorded options. Once the developer explicitly confirms a listed choice, call `$HOME/.local/bin/personal-agent answer --clarification ID --job JOB_ID --session WORKER_UUID --choice CHOICE --confirm` with the persisted IDs. An ambiguous response should remain unresolved.

Managed workers report `needs_clarification` in the supplied output schema, with the question, context, options, recommendation and consequence. End the turn and retain the assigned worktree. The supervisor handles delivery and resumption.

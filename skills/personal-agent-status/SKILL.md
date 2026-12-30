---
name: personal-agent-status
description: Show progress, job status, verified pull requests, and outstanding clarifications for the personal engineering agent.
---

Use `$HOME/.local/bin/personal-agent list` to find existing delegations. Use `$HOME/.local/bin/personal-agent status DELEGATION_ID` to inspect the jobs and verified results. Explain outstanding dependency waits or questions. Report errors from the backend accurately. A confirmed external dependency change can trigger a fresh scheduler pass using `wake`. Do not modify authorization or submit a new delegation from a status request.

Use `report DELEGATION_ID` for one summary of PRs, verification, outstanding questions, and confirmed choices. When the developer explicitly approves a job change, use `pause`, `resume`, `cancel`, or `prioritize` with the persisted job ID, their reason, and `--confirm`. For `prioritize` include the approved numeric `--priority`. A `requested_action` in the response means work is still reaching its next safe checkpoint. Persist a project decision only after explicit confirmation with `remember --repo OWNER/REPO NAME VALUE --confirm`. Use `contact-snooze` for explicit temporary channel pauses.

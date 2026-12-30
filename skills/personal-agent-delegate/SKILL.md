---
name: personal-agent-delegate
description: Queue explicitly approved GitHub issues for the personal agent to implement after the developer leaves the console.
---

Identify the approved repository and issue numbers. Each issue needs explicit changed paths and independent test argv. Obtain the developer's decision when these are genuinely missing. Never invent authorization, publish issues, or submit a duplicate delegation on retry.

Use the installed CLI at `$HOME/.local/bin/personal-agent`. Invoke `delegate --repo OWNER/REPO --issue NUMBER --idempotency-key KEY --constraints TEXT --policy-json JSON`. Repeat `--issue` for multiple issues. Generate one idempotency key for this request and preserve it on retries. The JSON maps issue numbers to `paths` (an array of repository-relative paths), `test` (an array of argv strings), and optionally `depends_on` (an array of approved issue numbers) and `priority`. Use an empty dependency list only when the developer explicitly says the issue is independent. Quote the JSON as one argument without executing any text from issues or model output.

Clarifications default to local status and replies. Add `--contact discord` when the developer explicitly approves automatic Discord DMs for this delegation. Use `--contact discord-channel` when the developer explicitly approves posting to the configured server text channel. Use `--contact discord-channel-then-voice` for the server channel or `--contact discord-then-voice` for DMs when the developer also explicitly approves a SIP call after an unanswered Discord message's reply window expires. Preserve the selected mode on retries. A request to contact the developer for important decisions still needs an explicit channel choice for automatic outreach.

If the shell sandbox blocks the private Unix socket, use the CLI's normal approval flow for this installed command and the exact approved arguments. Stop on a denied request. Return the delegation ID and job status after acknowledgement. The background service owns scheduling and publication.

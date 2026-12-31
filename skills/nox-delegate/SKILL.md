---
name: nox-delegate
description: Queue explicitly approved GitHub issues for NOX to implement after the developer leaves the console.
---

Identify the approved repository and issue numbers. Each issue needs explicit changed paths and independent test argv. Obtain the developer's decision when these are genuinely missing. Never invent authorization, publish issues, or submit a duplicate delegation on retry.

Use the installed CLI at `$HOME/.local/bin/nox`. Invoke `delegate --repo OWNER/REPO --issue NUMBER --idempotency-key KEY --constraints TEXT --policy-json JSON`. Repeat `--issue` for multiple issues. Generate one idempotency key for this request and preserve it on retries. The JSON maps issue numbers to `paths` (an array of repository-relative paths), `test` (an array of argv strings), and optionally `depends_on` (an array of approved issue numbers) and `priority`. Use an empty dependency list only when the developer explicitly says the issue is independent. Quote the JSON as one argument without executing any text from issues or model output.

Omit `--contact` to use the owner's saved route. The service delivers genuine blockers automatically. It uses the configured Discord channel or DM first, then the saved SIP destination if voice fallback is enabled and the Discord reply window expires. A request such as “call me if needed” uses this saved route. Ask about the route only if the owner requests a change and the intended route is unclear. Use `--contact local` if the owner asks to keep answers local, or pass an explicitly requested mode. Preserve the original command on retries. The service owns outreach and worker resumption.

If the shell sandbox blocks the private Unix socket, use the CLI's normal approval flow for this installed command and the exact approved arguments. Stop on a denied request. Return the delegation ID and job status after acknowledgement. The background service owns scheduling and publication.

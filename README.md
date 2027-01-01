<h1 align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="web/public/nox-wordmark-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="web/public/nox-wordmark-light.svg">
    <img src="web/public/nox-wordmark-light.svg" alt="NOX" width="240">
  </picture>
</h1>

<p align="center">Delegate &amp; step away. Your agents will call when needed.</p>

NOX is a private engineering agent for [Fly Sprites](https://docs.fly.io/sprites/quickstart). Delegate approved GitHub issues from Codex, let a background worker implement them, and get a tested pull request. If the worker needs a decision, NOX can reach you in Discord and follow up with a SIP call.

https://github.com/user-attachments/assets/d15dc399-cb0a-460e-87c6-60d454d76a9f

## ARCHITECTURE DIAGRAM

![NOX architecture showing how Fly Sprites, the coding agent, GitHub, Discord, Deepgram, and Telnyx connect](web/public/architecture_diagram.png)

## Install on the Sprite

From a checkout, run the wizard in an interactive terminal with Python 3.11 or newer:

```bash
python3 setup-nox.py
```

Choose the private agent for Codex and GitHub delegation, or enable Discord outreach and SIP fallback. The wizard configures GitHub CLI credentials, verifies access to one repository, and checks the installed NOX command, Codex skills, and private service. Choose **Open a fresh Codex session** at the end, or run `codex --no-daemon` later from the Sprite.

| Connection | What to configure |
| --- | --- |
| [Fly](https://fly.io/dashboard) | [Install Fly CLI](https://fly.io/docs/flyctl/install/) and grant the selected Sprite access to each [connector](https://docs.fly.io/sprites/sprites-2/connectors). |
| [Codex](https://learn.chatgpt.com/docs/auth) | Sign in with your ChatGPT account on the Sprite. |
| [GitHub](https://github.com/settings/installations) | Connect GitHub in Fly for issues and PRs. [Sign in with GitHub CLI](https://cli.github.com/manual/gh_auth_login) on the Sprite for authenticated Git clone and push. Grant access to the repositories you plan to delegate. |
| [Discord](https://discord.com/developers/applications) | For outreach, install a bot with View Channel, Send Messages, and Read Message History in your channel. Save its token in the Fly connector. Copy the app’s **Public Key** from **General Information** into the wizard. For DMs, use a [custom API connector](https://docs.fly.io/sprites/api/2026-12-01/connectors/create-a-custom-api-connector) if the built-in connector cannot open a DM. |
| [Telnyx](https://portal.telnyx.com/) | Save the API key in Fly. Provide a [Voice API Call Control application](https://developers.telnyx.com/docs/voice/programmable-voice/voice-api-fundamentals), approved E.164 caller ID, account webhook signing public key, and full SIP address for your registered client, such as [Linphone](https://www.linphone.org/). |
| [Deepgram](https://console.deepgram.com/) | Create a [project API key](https://developers.deepgram.com/docs/create-additional-api-keys) and save it in the Fly connector. NOX uses it to speak the question and transcribe your reply. |

If you enable outreach, configure Discord, Telnyx, and Deepgram. Use the exact HTTPS callback URLs the wizard prints.

| Portal field | Sprite endpoint |
| --- | --- |
| Discord app → General Information → [Interactions Endpoint URL](https://docs.discord.com/developers/interactions/overview) | `nox-discord`, port `8081`, path `/discord/interactions`. Save after the wizard starts NOX so Discord can verify the signed callback. |
| Telnyx Mission Control → Voice API → your application → [Webhook URL](https://developers.telnyx.com/docs/voice/programmable-voice/voice-api-fundamentals) | `nox-voice`, port `8082` for new endpoints, path `/telnyx`, or your existing receiver URL and port. Select API v2 and POST where available. NOX also supplies the URL when dialing. |

Outreach setup verifies the receivers and Deepgram speech and transcription with a synthetic phrase. The NOX control socket stays private. To package the same installer as a standalone file, run `python3 setup-nox.py --package /path/to/downloads/setup-nox.py`.

For a CLI-only install on a prepared Sprite, run `bash install.sh --register`. For an upgrade from a previous installation, rerun the wizard and approve the migration, or run `bash install.sh --register --migrate`. Upgrades preserve existing jobs, settings, and worktree paths. Run the wizard afterward to finish or verify voice configuration. If you scheduled a recheck automation, update its command to the new `nox` path. Run `bash uninstall.sh` to remove installed commands, skills, and the registered NOX service. Saved state remains available.

## Delegate an issue

In Codex on the Sprite, ask:

> Use NOX to implement https://github.com/OWNER/REPO/issues/42 and open a PR.

Codex uses the `nox-delegate` skill. It asks for any missing approval of the file paths, independent test command, or issue dependencies. The CLI submits the job to the NOX service over a private Unix socket and returns a delegation ID. You can close the Codex terminal after submission.

The service persists jobs in SQLite and schedules managed Codex workers in separate Git worktrees. It verifies the approved change scope and runs the approved test command before it pushes a branch and opens a PR. Dependencies, retries, and pauses are tracked in the queue.

For direct CLI use, give NOX a JSON policy keyed by issue number. Each entry has `paths`, `test` as an argument array, and `depends_on` as a list of issue numbers. You can also set `priority`.

```bash
nox delegate --repo OWNER/REPO --issue 42 \
  --idempotency-key issue-42-first-run --policy approved-policy.json
nox report DELEGATION_ID
```

Other installed skills are `nox-plan` for drafting and publishing approved issues, `nox-status` for progress, `nox-clarify` for local blocker answers, and `nox-manager` for supervised scheduling and clarification decisions.

## Answer a blocker

1. The worker records a question and its options, then pauses in its worktree. NOX uses your saved Discord route automatically. Reply directly to the bot’s message in natural language or with a numbered confirmation such as `confirm 2`. A clear answer resumes the worker. Reply `skip` to stop automatic outreach for that question.
2. If a delivered Discord question expires unanswered and SIP is configured, Telnyx calls your saved client. Deepgram speaks the question and transcribes your reply. After hangup, Discord shows the question and the interpreted choice. Select **YES** or select **Other** and type your answer. An unclear answer leaves the question open.
3. NOX posts `the agent has resumed with the task` before queuing the original worker session. It continues in the same worktree.

The owner-only `~/.config/nox/config.toml` holds contact destinations, time zone, allowed hours, cooldowns, and budgets. The default reply window is 15 minutes. NOX uses a server channel when configured, otherwise a DM, and binds each delegation to the saved recipients. Set `default_mode = "local"` in `[contact]` to keep new delegations local or pass `--contact local` for one delegation. Without a contact profile, use `nox clarification ID` and `nox answer --help` for local replies. Provider settings are stored separately in `discord.toml` and `voice.toml`. Configure a different profile with `NOX_CONFIG`.

## Operate NOX

| Task | Command |
| --- | --- |
| Check service, connectors, or repository access | `nox doctor --connectors --repo OWNER/REPO` |
| List or inspect jobs | `nox list`, `nox status DELEGATION_ID`, `nox report DELEGATION_ID` |
| Change a job | `nox pause`, `resume`, `prioritize`, or `cancel` with the job ID, reason and `--confirm` |
| Save a project decision | `nox remember --repo OWNER/REPO NAME VALUE --confirm` |
| Temporarily pause outreach | `nox contact-snooze discord --until TIMESTAMP --confirm` or replace `discord` with `voice` |
| Recheck queued work | `nox wake` |

For sleeping Sprites, use the [scheduled recheck helper](scripts/sprite_recheck.sh) with [Fly automations](https://docs.fly.io/sprites/sprites-2/automations). See [Sprite troubleshooting](https://docs.fly.io/sprites/sprites-2/troubleshooting) for leases and service diagnostics.

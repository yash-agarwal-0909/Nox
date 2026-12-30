# Personal Engineering Manager

A personal agent for delegating a GitHub backlog from Codex on a Fly.io Sprite. Live Sprite tests have verified persistence, Codex session resumption, GitHub PR publication, serial backlog processing, and text clarification. The Phase 6 Sprite verifier also confirmed installation, reinstallation, and background PR creation with a Sprite lease. See [PROGRESS.md](PROGRESS.md) for the current gate and handover.

## Install on the Sprite

From a local checkout, run the full terminal setup:

```bash
python3 setup-nox.py
```

The wizard needs an interactive terminal with Python 3.11 or newer. It guides Fly, Codex and GitHub authorization, installs NOX on the selected Sprite, and walks through Discord, Telnyx, Deepgram, and the HTTPS voice receiver. Follow the printed links to grant connector access and enter provider keys in Fly. The wizard checks the receiver without making a call. You can rerun it after finishing a provider step.

To distribute one downloadable file, run `python3 setup-nox.py --package /path/to/downloads/setup-nox.py` from the release checkout. Publish that generated file from a dedicated HTTPS download endpoint. It contains the installer, NOX source, skills and guidance. Recipients download the file and run `python3 setup-nox.py` locally. Keep the public download directory separate from NOX configuration, runtime data, and the control service.

When you choose to open Codex at the end of setup, the wizard runs `codex --no-daemon` on the Sprite so the terminal session uses its own app server. To open another session later, run the same command inside the Sprite.

### Install manually

Codex is the active runtime for setup, deployment, and live acceptance. The Claude Code profile is an optional stretch feature with live acceptance deferred.

With the existing Codex and GitHub CLI logins available inside the Sprite, run from the deployed source directory:

```bash
bash install.sh --register
"$HOME/.local/bin/personal-agent" doctor --connectors
```

Installation uses the current user, an offline Python virtual environment, versioned application code, an owner-only local socket, and a process-only Sprite service. It inserts an identifiable managed block into the active global Codex guidance file and installs the skills under `~/.agents/skills`. Start a new Codex session for skill and guidance discovery. Give Codex the GitHub repository or issue link when you request work. GitHub credentials determine repository access, and automatic delegation still requires an approved issue policy. To check API and native Git read access for a specific repository, run `personal-agent doctor --repo OWNER/REPO`. The installer backs up existing guidance, validates the existing app configuration on rerun, and preserves credentials, jobs, and worktrees. Use `bash uninstall.sh` to unregister the managed service and remove owned commands and guidance. Existing state, backups, and modified skill files remain available. [Codex global guidance](https://learn.chatgpt.com/docs/agent-configuration/agents-md), [Codex skills](https://learn.chatgpt.com/docs/build-skills)

When automatic execution is enabled, delegation requires an approved JSON policy with issue paths and test argv. The service schedules after a new delegation or confirmed answer and rechecks eligible work approximately once a minute while awake. It uses bounded Sprite keep-awake leases during active work and outreach. `personal-agent list` shows recent delegations. Run `personal-agent wake` for an immediate eligibility pass. [Fly.io Sprite leases](https://docs.fly.io/flyctl/cmd/fly_sprites_keep-awake)

Set `ORG` and `SPRITE` to the replacement deployment in the commands below. The [Sprites 2 operator guide](docs/sprites-2.md) covers backend and connector verification, scheduled rechecks, guarded checkpoints and manual rollback, voice URL exposure, the Discord acceptance gate, and egress and spend previews. [Forking for untrusted repositories](docs/sprite-forks.md) is deferred.

## Browser workspace

### Judge demo in `web_final`

The frontend opens a separate proposal-only agent. Pick one open GitHub issue, start the demo, listen to the Deepgram clarification, and record a reply. **Use this reply** sends the reviewed transcript to the agent. The agent opens one pull request with the proposed approach in its description. The proposal branch contains an empty commit and zero file changes. The judge can read the approach in the demo even if the repository is private. Runs start on submission.

The browser demo can use its own TOML profile. Pass your writable demo repository with `--repo` when starting the demo. Set `PERSONAL_AGENT_DEMO_TOKEN` to the same random server-only value in the agent and frontend environments, generated once with `openssl rand -hex 32`. Start the demo agent on the Sprite from the deployed source tree. The agent uses the Sprite's GitHub and Deepgram connectors and the local Codex login. To preselect a known open issue, add `--issue NUMBER`.

```bash
PYTHONPATH=src python3 -B -m personal_agent.demo \
  --config "$HOME/.config/personal-agent/browser-demo.toml" \
  --repo yash-agarwal-0909/personal-agent-test \
  --state "$HOME/.local/state/personal-agent-browser-demo"
```

For a frontend running on your laptop, forward the demo agent's loopback port using the Sprite's SSH connection. Leave the tunnel running in one terminal.

```bash
ssh -N -L 127.0.0.1:8767:127.0.0.1:8767 "${SPRITE}--default--${ORG}@sprites.dev"
```

Start the frontend in a second terminal with the same server token exported.

```bash
PERSONAL_AGENT_DEMO_URL=http://127.0.0.1:8767 pnpm --dir web_final dev
```

Open `http://localhost:3000`. For an end-to-end run entirely on your laptop, run the same Python command locally with `--github gh`, an authenticated GitHub CLI with write access to the selected repository, an authenticated Codex CLI, and `DEEPGRAM_API_KEY` in the Python process environment. For a judge opening the site on another device, serve the frontend over HTTPS so the browser can access the microphone. The server forwards microphone recordings to Deepgram, keeps the transcript with the run for up to a day, and discards the uploaded audio.

### Owner workspace

From the project source directory, start the site and open `http://127.0.0.1:8765`.

```bash
PYTHONPATH=src python3 -m personal_agent.web
```

The landing page adapts the supplied template in `source/` and uses local HTML, CSS, JavaScript, and an optimized WebP plate. The interactive call and Discord examples are illustrated. The web workspace runs directly on Python and needs no frontend build step.

The demo loads open issues from public GitHub repositories without an account. Visitors can select up to five issues, look up a specific issue number, and submit a prompt. The example uses `superfly/flyctl#6439` when open. Submission creates a durable request and a private-by-link receipt. Visitors with the link can read the full prompt, so keep secrets out of it. GitHub applies anonymous request limits.

Start a separate owner workspace on the agent host to review requests, start approved work, and answer clarifications. To review requests from the demo process, run both on the same host with an explicit `--inbox` pointing to the same SQLite file. Use separate ports and run the public process without the agent's credentials or config.

```bash
PYTHONPATH=src python3 -m personal_agent.web --port 8766 \
  --inbox /absolute/path/to/web-requests.sqlite3 \
  --config "$HOME/.config/personal-agent/config.toml" \
  --repo OWNER/REPO --policy approved-policy.json
```

Use the following shape for `approved-policy.json`, substituting an open issue number, approved file paths, and the test command you have reviewed. The owner workspace applies the policy only to the repository specified by `--repo`. Add one policy entry per approved issue.

```json
{
  "17": {
    "paths": ["scripts/discord_digest_layout.py", "tests/test_discord_digest_layout.py"],
    "test": ["python3", "-B", "-m", "unittest", "discover", "-s", "tests", "-p", "test_discord_digest_layout.py", "-v"],
    "depends_on": []
  }
}
```

Open `/runs` on the owner instance and enter the access code printed by its terminal. Keep this instance on loopback. When the process runs on a remote Sprite, forward its port through your authorized SSH connection. [Sprites SSH forwarding](https://docs.fly.io/sprites/sprites-2/ssh)

```bash
ssh -N -L 127.0.0.1:8766:127.0.0.1:8766 "${SPRITE}--default--${ORG}@sprites.dev"
```

The owner dashboard reads persisted run state and sends approved delegation and clarification actions through the existing same-user Unix socket. Browser-run clarifications use local confirmation. Use the existing CLI opt-in for Discord or SIP outreach. Public requests can be accepted only for approved issues and a repository configured by the owner. The public receipt shows the outcome of that review. Execution details stay in the owner workspace.

The setup page links the private historical run for `YashIIT0909/personal-agent-test#17` and PR #18. Those links require repository access. The demo process is intended as request intake and has no isolated public Codex executor.

## Manage an existing delegation

`report` returns the status and verified PR for each issue, test commands and results, outstanding questions, and confirmed decisions. Use the job IDs from `status` for operator controls.

```bash
personal-agent report DELEGATION_ID
personal-agent pause JOB_ID --reason 'Review the implementation' --confirm
personal-agent resume JOB_ID --reason 'Continue from the saved worktree' --confirm
personal-agent prioritize JOB_ID --priority 50 --reason 'Needed for the release' --confirm
personal-agent cancel JOB_ID --reason 'Issue was withdrawn' --confirm
```

Pause and cancel during an active turn take effect at the next safe checkpoint. If publication is already in progress and succeeds, the job reports the resulting PR. A resumed blocker still requires the original confirmed answer. Priorities affect the next dispatch and dependency checks still apply. Transient GitHub transport failures and safely resumable timeouts get up to three automatic retries with backoff. Authentication and usage limits still require `wake --after-runtime-recovery` after account recovery.

Save or remove project decisions explicitly. The manager and worker read them as repository-scoped context. For a temporary preference, snooze outgoing Discord or voice contact until a timestamp with a time zone. Discord replies to messages already sent can still be collected.

```bash
personal-agent remember --repo OWNER/REPO database 'Use PostgreSQL' --confirm
personal-agent decisions --repo OWNER/REPO
personal-agent forget --repo OWNER/REPO database --confirm
personal-agent contact-snooze voice --until '2027-01-01T08:00:00+05:30' --confirm
personal-agent contact-snooze voice --clear --confirm
```

Use `worktree-clean JOB_ID --confirm` to remove a clean completed worktree after rechecking its PR and commit. The job record, branch, and verification history remain reviewable. Use `voice-forget CLARIFICATION_ID --confirm` to delete an automatic voice receipt. Any confirmed choice remains in the clarification record.

### Recheck a sleeping Sprite

The optional Sprites 2 exec automation runs `wake --wait` to retry the private socket during service startup and trigger a background eligibility pass. It defaults to every 15 minutes and uses the time zone reported by `personal-agent doctor` for the Sprite's contact profile. Preview the definition from the operator terminal with the absolute in-Sprite paths.

```bash
bash scripts/sprite_recheck.sh "$ORG" "$SPRITE" --timezone "$PROFILE_TZ" \
  --agent-bin "$AGENT_BIN" --agent-config "$AGENT_CONFIG" --paused
```

Use the operator guide to create the paused definition, inspect it, and enable the schedule. `personal-agent doctor automation` checks it through the Fly CLI from outside the Sprite. Normal idle rules apply after the automation command exits. The replacement Sprite has the 15-minute recheck enabled in `Asia/Kolkata`. [Provisioning and doctor commands](docs/sprites-2.md#schedule-sleeping-sprite-rechecks) · [Live verification status](PROGRESS.md#sprites-2-platform-verification)

## Local tests

Run on Linux with Python 3.11 or newer. The tests make no external requests. The voice receiver fixtures use the optional `aiohttp` dependency and local loopback sockets. The control-service tests use Unix sockets.

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

## Run the private service

Create a configuration in a directory controlled by your operating-system user. The example uses a relative state path beside the config file. A state directory must be owned by the service user and accessible only to that user. Without `state_dir`, the service uses `$XDG_STATE_HOME/personal-agent` or `~/.local/state/personal-agent`.

```toml
state_dir = "state"
```

Run the service in one terminal and use the CLI in a second terminal. Replace the config path and repository with the ones you configured.

```bash
PYTHONPATH=src python3 -m personal_agent.main --config /path/to/config.toml
```

```bash
export PYTHONPATH=src
python3 -m personal_agent.cli --config /path/to/config.toml health
python3 -m personal_agent.cli --config /path/to/config.toml delegate \
  --repo OWNER/REPO --issue 1 --issue 2 --idempotency-key local-demo-1
python3 -m personal_agent.cli --config /path/to/config.toml status DELEGATION_ID
```

Run `status` with the ID printed by `delegate`. Restart the service with the same config to retrieve the same delegation and job IDs. A repeated submission with the same idempotency key and request returns the existing delegation. Reusing the key with changed issue order, repository, or constraints returns a conflict.

The control protocol is one newline-terminated JSON object per request and response over `control.sock`. The service checks the Linux peer UID and restricts the socket to its owner. The CLI is the supported local entry point. A package install exposes equivalent commands named `personal-agent-service` and `personal-agent`.

Set `runtime = "codex"` in the TOML file to report the installed CLI version and saved ChatGPT login in service health. The default `runtime = "fake"` reports readiness without a model invocation. In this phase, an operator starts one queued job explicitly using the worker command.

## Verify persistence on an existing Sprite

From a normal terminal with an existing Fly login, run the Phase 1 acceptance script from the project directory. Pass your existing organization, Sprite, and authorized repository slug.

```bash
bash scripts/sprite_phase1.sh ORGANIZATION SPRITE OWNER/REPO
```

The script uploads the source to the existing Sprite, registers a temporary process-only service, and checks readiness and a two-issue delegation. It restarts the service through Fly, verifies a new instance returns the same delegation and job IDs, and confirms that replaying the submission creates no duplicate. It unregisters its temporary service at the end and prints the Sprite directory holding the test state. The service uses no public port or keep-awake lease. [Fly.io service registration](https://docs.fly.io/flyctl/cmd/fly_sprites_services_register)

## Verify Codex session continuity on an existing Sprite

This test uses three short turns against the saved ChatGPT login on the Sprite. From the local project directory, pass your existing organization and Sprite to the script:

```bash
bash scripts/sprite_phase2.sh ORGANIZATION SPRITE
```

The probe starts a manager and a worker session in the same private test workspace. They receive different details. It then resumes the manager by its UUID and checks that it returns its own original detail from conversation history. The resulting JSON includes both session IDs and `exact_session_resume: true` on success. The adapter keeps the CLI's authentication and session files in its normal configuration, strips model API key overrides from subprocesses, and uses the read-only shell sandbox for the probe. [Codex non-interactive mode](https://learn.chatgpt.com/docs/non-interactive-mode)

## Run one approved GitHub issue on the Sprite

The worker uses the GitHub connector for issue metadata and PR operations and the Sprite's GitHub CLI credential helper for native Git by default. It checks out an issue in a separate branch and worktree, records the worker session, checks the changed paths, and runs the supplied verification command in the Codex command sandbox. Only a verified commit on the issue branch can be published. The one-shot worker retains the worktree and state for review. [Fly.io connector documentation](https://docs.fly.io/sprites/sprites-2/connectors)

From the local project directory, run the acceptance script against an existing approved issue. Supply the paths approved for the change and the exact test command you authorize.

```bash
bash scripts/sprite_phase3.sh ORGANIZATION SPRITE OWNER/REPO \
  --issue ISSUE_NUMBER --allow-path path/to/file --allow-path tests/path/to/test \
  -- python3 -B -m unittest discover -s tests -v
```

For a disposable repository, `--demo` explicitly approves creating or reusing one issue to add a GitHub issue-reference parser and tests. It uses two fixed paths and a focused unittest command. A successful run prints the verified PR, commit, session ID, and test argv, and checks that the remote default branch tip was stable throughout. The job identity is durable for retries after publication errors.

## Plan and process an approved backlog

Delegate issues through the local CLI first. On the Sprite, save a JSON policy keyed by the approved GitHub issue numbers. A policy names the paths and test argv each worker can use. It can also pin the dependency list and give the issue a numeric priority. An empty `depends_on` marks an independent issue. With `depends_on` omitted, the manager may infer dependencies from the approved backlog.

```json
{
  "101": {
    "paths": ["scripts/example.py", "tests/test_example.py"],
    "test": ["python3", "-B", "-m", "unittest", "discover", "-s", "tests", "-v"],
    "depends_on": [],
    "priority": 10
  }
}
```

```bash
personal-agent-backlog --config /path/to/config.toml \
  --delegation DELEGATION_ID --policy /path/to/approved-policy.json
```

The manager starts a separate Codex conversation and proposes an order and dependencies. The supervisor validates the plan, saves it with the manager UUID, and runs eligible workers serially. A dependent issue waits until GitHub confirms its prerequisite was merged and the merge commit is reachable from the intended default-branch tip. Rerunning the backlog command reuses the stored plan and rechecks availability. The summary lists each job, its status, independently run tests, and verified PR.

Run `bash scripts/sprite_phase4.sh ORGANIZATION SPRITE OWNER/REPO --policy /path/to/approved-policy.json` for an existing set of two independent issues and a dependent issue. For the fixed disposable fixtures, `--demo` explicitly approves creating or reusing three issues for the live gate. The script verifies two separate PRs, distinct worker sessions and worktrees, serial timestamps, and a dependent job held before its worker starts.

## Answer a clarification by text

When a worker reports a blocker, the supervisor saves the question, options, and worker UUID. The manager reviews the blocker in its existing session. Once it asks for a human choice, retrieve the clarification using the ID in the backlog report or job status.

```bash
personal-agent --config /path/to/config.toml clarification CLARIFICATION_ID
personal-agent --config /path/to/config.toml answer \
  --clarification CLARIFICATION_ID --job JOB_ID --session WORKER_UUID --choice CHOICE --confirm
```

Run the backlog command again with the original policy. The manager confirms that the recorded choice matches the developer's answer. The worker resumes in the same worktree and session. Verification can pass an approved `{confirmed_choice}` argument to a test command to check that the code reflects the selected option.

For the live test, `bash scripts/sprite_phase5.sh ORGANIZATION SPRITE OWNER/REPO --demo` explicitly approves one fixture issue and runs until the worker asks the developer to choose a default notification channel. A separate `--answer` invocation submits `email` or `in-app` through the private local control socket, restarts the backlog, and verifies the resulting PR. The issue implements a function that returns the selected string. [Phase 5 test commands](PROGRESS.md#phase-5-answer-command-used-for-the-live-gate)

## Verify natural delegation and detached execution

`bash scripts/sprite_phase6.sh ORGANIZATION SPRITE OWNER/REPO --demo` authorizes one fixture issue on the disposable repository and installs the agent twice. It prints a clean demo checkout path and a prompt for the normal Codex CLI. Open the existing Sprite console, change to that checkout, and run `codex`. Ask which personal-agent skills it loaded, then give it the printed prompt. Copy the delegation ID from the receipt and close Codex and the console.

Back in the local project directory, run:

```bash
bash scripts/sprite_phase6.sh ORGANIZATION SPRITE OWNER/REPO --verify DELEGATION_ID
```

The verifier leaves the Sprite disconnected for a minute, then checks the independently tested PR, manager and worker UUIDs, and the recorded lease acquisition and release. It verifies the default branch and interactive checkout stayed unchanged during the demo.

## Verify prerequisites on an existing Sprite

Use a terminal with Fly.io network access and your existing Fly CLI login. Set the organization, Sprite, and the slug of an existing, non-empty disposable repository you own and authorize for this test. Run from the local project directory. `auto` tries the Sprite's existing HTTPS configuration, the GitHub CLI credential helper if installed, then the Sprite's existing SSH configuration. Choose `https`, `https-gh`, or `ssh` instead if the working path is known.

```bash
hackmas_fly="$(command -v fly || command -v flyctl || printf '%s\n' "$HOME/.fly/bin/fly")"
hackmas_org="$ORG"
hackmas_sprite="$SPRITE"
hackmas_demo_repo=OWNER/REPO
hackmas_git_transport=auto
hackmas_remote="/tmp/hackmas-preflight-$(python3 -c 'from uuid import uuid4; print(uuid4().hex)').py"

"$hackmas_fly" sprites exec -o "$hackmas_org" -s "$hackmas_sprite" \
  --no-port-forward --no-stdin \
  --file "scripts/sprite_preflight.py:$hackmas_remote" \
  -- python3 "$hackmas_remote" --repo "$hackmas_demo_repo" \
  --git-transport "$hackmas_git_transport"
```

The JSON report identifies the Python, Git, and Codex versions, Codex's saved login method, and the discovery status of GitHub and Telnyx. It verifies GitHub repository identity through the connector, probes the Telnyx Call Control application list, checks out the authorized repository in a temporary directory, and attempts a Git push dry run. On failure, it reports a fixed reason and the failed step. The script removes its temporary checkout. It sends only GET requests through the connector gateway and omits gateway URLs, provider response bodies, and raw Git output from the report. [Fly.io connector documentation](https://docs.fly.io/sprites/sprites-2/connectors)

A zero exit code means the preflight verified saved ChatGPT login, GitHub repository identity through the connector, native Git checkout and push dry run, and discovery of the Telnyx connector. The Telnyx application-list response is a diagnostic for the later voice phase. The actual model turn and continuation, GitHub branch publication and PR, and Telnyx call control and media still require their respective live gates. The preflight installs no service, and the uploaded file can be removed after verification.

## Check voice connectors on an existing Sprite

From the project directory, run this read-only diagnostic with the Fly CLI and your existing login. It discovers Telnyx and Deepgram and sends a Telnyx application-list GET through the Sprite gateway.

```bash
fly sprites exec -o "$ORG" -s "$SPRITE" --no-port-forward --stdin \
  -- python3 -B - --voice-only < scripts/sprite_preflight.py
```

`voice_connectors_discovered: true` means Fly returned both internal HTTP gateways. The Telnyx application-list status is reported separately. The diagnostic leaves `voice_round_trip` and `telnyx_write_operations` unverified until a separately authorized live test. [Fly.io connector discovery](https://docs.fly.io/sprites/sprites-2/connectors)

With approval to use Deepgram quota, run the synthetic speech round trip separately. It makes at most one synthesis request and one transcription request. `deepgram_round_trip: true` confirms the returned transcript matches the fixed test phrase.

```bash
fly sprites exec -o "$ORG" -s "$SPRITE" --no-port-forward --stdin \
  -- python3 -B - --deepgram-smoke < scripts/sprite_preflight.py
```

For personal SIP setup, ask Codex on the Sprite to check the existing voice settings and tell you what is missing. It can reuse a working local configuration, probe connector access, and verify the Sprite callback without dialing. On a fresh setup, confirm the SIP address to ring and supply only the settings the agent could not obtain. See [Set up personal SIP calling](docs/sprites-2.md#set-up-personal-sip-calling) for the workflow and the connector results.

Set up the optional receiver dependency on the Sprite in a private virtual environment.

```bash
python3 -m venv "$HOME/.local/state/personal-agent/phase8-receiver-env"
"$HOME/.local/state/personal-agent/phase8-receiver-env/bin/python" \
  -m pip install 'aiohttp>=3.13.3,<4'
```

With port 8080 reserved for the voice receiver's public service URL, run the receiver fixtures and the HTTPS preflight from the local project directory. The preflight checks that the WebSocket accepts an authenticated connection and carries a synthetic audio frame. [Verify service exposure](docs/sprites-2.md#verify-public-and-private-service-exposure)

```bash
bash scripts/sprite_phase8.sh "$ORG" "$SPRITE" --test
bash scripts/sprite_phase8.sh "$ORG" "$SPRITE" --preflight
```

For a separately approved SIP exchange, run the same script with `--dial` while the configured Linphone recipient is ready. Telnyx limits the connected call to 30 seconds. The receiver checks Telnyx signatures, stores deduplicated call-event metadata in SQLite, and sends the inbound audio to Deepgram from memory. The dial marker prevents a second attempt in the same test state. See [PROGRESS.md](PROGRESS.md) for the live call and worker-resumption gates.

The separately approved `--ask-confirmation-preference` demo asks whether future answers should be confirmed by text or during the call. The accepted spoken responses are “text” and “call.” The demo reports the recognized choice for review. The receiver asks Telnyx to open an authenticated media stream before ringing, so a failed handshake can be reported before the question plays. `--verify-confirmation-audio` uses a separate dial marker for one explicitly approved follow-up to that demo.

To test voice on a persisted worker clarification, first use the existing automatic Sprite service and the explicitly approved demo repository. The preparation command can create one fixture issue and submits the approved execution policy. Wait for it to print the clarification ID and options.

```bash
bash scripts/sprite_phase8.sh "$ORG" "$SPRITE" --prepare-clarification
```

With separate approval for one call, use that clarification ID. The agent reads the assessed question and lists its choices. You can say the option, its number, or a full reply such as “Keep it concise.” When the reply needs interpretation, the receiver passes the full Deepgram transcript and the offered options to an ephemeral Codex turn. Codex proposes one listed choice or leaves an unclear reply unresolved. The voice receipt contains the proposed choice and the identifiers needed to resume the worker.

```bash
bash scripts/sprite_phase8.sh "$ORG" "$SPRITE" --call-clarification CLARIFICATION_ID
```

If a previous call produced no receipt and the clarification is still pending, approve a new call by adding a unique label such as `--attempt natural-reply`. The confirmation command uses the same clarification ID.

Review the printed choice. If it matches what you said, explicitly confirm it through the private control socket and verify the resulting worker run. The verification checks the original worker session and worktree, independent tests, the PR, and the unchanged default branch.

```bash
bash scripts/sprite_phase8.sh "$ORG" "$SPRITE" --confirm-clarification CLARIFICATION_ID CHOICE --confirm
bash scripts/sprite_phase8.sh "$ORG" "$SPRITE" --verify-clarification CLARIFICATION_ID
```

## Verify restart recovery

The automatic service preserves interrupted worktrees and pauses their jobs for review after their subprocesses release the worker lock. Other eligible work can continue. Pending blocker questions and already verified commits remain eligible for review or publication after a restart. New PRs list the changed files and the verified commit. The approved test command stays in the private job record.

An authentication or usage-limit error pauses automatic dispatch across restarts. After restoring the account access or allowance, run `personal-agent wake --after-runtime-recovery` to release the queue. Interrupted worker jobs remain paused for inspection.

Run the recovery fixtures on the existing Sprite, then upgrade the registered service while its queue is idle. The upgrade checks readiness and preservation of stored job, session and PR identifiers. Use the direct Sprite shell for the optional pre-upgrade checkpoint. [Checkpoint and upgrade commands](docs/sprites-2.md#checkpoint-before-an-upgrade-or-risky-job)

```bash
bash scripts/sprite_phase9.sh "$ORG" "$SPRITE" --verify
bash scripts/sprite_phase9.sh "$ORG" "$SPRITE" --install
```

## Phase 7 · Discord text clarification

Use a Discord bot you administer and a single Discord user who has opted in to receive its DMs. By default the agent discovers `discord` and sends requests through the internal gateway. On the replacement Sprite, the built-in Discord connector accepted bot identity checks and returned HTTP 403 for opening a DM. Use a Fly Custom API connector to test the DM workflow on this deployment. The connector needs `POST /api/v10/users/@me/channels`, `POST /api/v10/channels/{channel_id}/messages`, and `GET /api/v10/channels/{channel_id}/messages` when the upstream base is `https://discord.com`. `personal-agent doctor --connectors` reports discovery without sending a DM. [Fly connector discovery](https://docs.fly.io/sprites/sprites-2/connectors) · [Discord DM API](https://docs.discord.com/developers/resources/user#create-dm) · [Discord message API](https://docs.discord.com/developers/resources/message#get-channel-messages)

For manual use without a `[contact]` table, create an owner-only `discord.toml` beside `config.toml` with the developer's Discord ID. With `[contact].discord_recipient` set, that field supplies the default ID and a standard Discord connector needs no separate settings file.

```toml
recipient_id = "123456789012345678"
```

For a Custom API connector, set the base URL to `https://discord.com` and select Authorization header auth with prefix `Bot`. Enter the bot token in Fly and grant the Sprite access. Set `connector = "YOUR_CONNECTOR_NAME"` in `discord.toml`. If its upstream base already ends in `/api/v10`, also set `api_path = ""` and use the relative routes from the connector's usage instructions when setting its policy. The default transport uses the credential held by Fly. The legacy direct transport is available with explicit `transport = "direct"` and a `bot_token` in the owner-only file. [Fly Custom API connectors](https://docs.fly.io/sprites/api/2026-12-01/connectors/create-a-custom-api-connector)

For a clarification in `awaiting_answer`, approve one DM and send it from the Sprite shell:

```bash
"$HOME/.local/bin/personal-agent" discord-send CLARIFICATION_ID --send
```

In Discord, use **Reply** on that specific DM and type `confirm 2` for option 2. Then collect it in the Sprite shell:

```bash
"$HOME/.local/bin/personal-agent" discord-receive CLARIFICATION_ID
```

The reply must arrive and be collected within the 15-minute window. The receiver verifies the configured sender, DM channel, original message and explicit option number. It records an accepted reply once and submits it through the existing worker clarification API. Review `personal-agent status DELEGATION_ID` for the original session, verification and PR. An expired or uncertain Discord delivery leaves the clarification open for the existing text workflow or a separately authorized call.

## Automatic clarification outreach

Automatic outreach starts when the manager determines a persisted worker blocker requires the developer. Approve the channel when you delegate. The default is `local`, which shows the question through `personal-agent clarification` and accepts a confirmed local answer. Existing delegations retain that default.

### Configure the contact policy

In the owner-only `config.toml` of the automatic Codex service, add the following table. Set the Discord user ID, time zone, and allowed sending window, then run `sprite-env service restart SERVICE_NAME` so the registered service reads the policy. If `discord.toml` also specifies a `recipient_id`, the two IDs must match.

```toml
[contact]
discord_recipient = "123456789012345678"
timezone = "Asia/Kolkata"
window_start = "09:00"
window_end = "20:00"
messages_per_day = 3
calls_per_day = 1
cooldown_minutes = 15
reply_minutes = 15
# sip_destination = "sip:developer@example.com"
```

The window includes its start and excludes its end. An overnight window such as `22:00` to `06:00` uses the start date's budget through midnight. For explicit all-day approval, replace both window fields with `all_day = true`. The daily budget and cooldown apply per channel for the profile. The allowed settings are 1–10 messages, 1–3 calls, a 1–120 minute cooldown, and a 2–30 minute reply window. Each job can make one automatic DM attempt and one automatic call attempt, with uncertain attempts counted. Attempts and provider rate-limit delays survive restarts. The service rechecks the destination in the provider file against the delegation approval before delivery. Run `personal-agent doctor` to validate the local channel configuration.

For automatic outreach in a Discord server, set `discord_channel = "CHANNEL_ID"` in `[contact]` and explicitly delegate with `--contact discord-channel`. The bot needs View Channel, Send Messages, and Read Message History there. Enable Message Content Intent if Discord withholds the text of replies. The approval binds the exact channel and configured user. The agent accepts a reply from that user only when it references the original message in the same channel. [Discord channel permissions](https://support.discord.com/hc/en-us/articles/10543994968087-Channel-Permissions-Settings-101) · [Discord message API](https://docs.discord.com/developers/resources/message)

Discord replies can be collected during quiet hours. If delivery must wait for a contact window, cooldown, budget, or provider delay, status shows the reason. A question is eligible for automatic outreach for 24 hours after manager review. With Sprite leases enabled, the service stays awake to collect replies during an active Discord window and while it places a call. A sleeping Sprite rechecks deferred outreach when it next wakes. [Fly.io Sprite sleep and keep-awake](https://docs.fly.io/sprites/sprites-2/troubleshooting) · [Discord rate limits](https://docs.discord.com/developers/topics/rate-limits)

For SIP fallback, set `sip_destination` to the same full `sip:` address as the owner-only `voice-test.toml` beside the selected `config.toml`. Use the existing Telnyx and Deepgram connectors and the approved HTTPS callback on the voice receiver's service URL. Install `aiohttp` into the existing service environment for automatic calls. The configured contact window, daily call budget, and cooldown apply to SIP. The commands below use the default installation layout.

```bash
agent_python="${XDG_DATA_HOME:-$HOME/.local/share}/personal-agent/.venv/bin/python"
"$agent_python" -m ensurepip
"$agent_python" -m pip install 'aiohttp>=3.13.3,<4'
```

### Verify an opted-in delegation

Use a fresh approved issue in the disposable repository whose acceptance criteria explicitly require the developer to choose one of two options. Supply its approved paths and test command in `approved-policy.json`. This delegation approves one automatic Discord DM per job. Use `--contact discord-channel` for the configured server text channel. The operator guide has the full gateway, session, PR, and default-branch checks. [Discord outreach gate](docs/sprites-2.md#verify-automatic-discord-outreach)

```bash
personal-agent delegate --repo OWNER/REPO --issue ISSUE_NUMBER \
  --idempotency-key outreach-discord-demo --policy approved-policy.json --contact discord
personal-agent status DELEGATION_ID
```

When the Discord message arrives, use Discord Reply and enter `confirm 2` for the second option. The service collects the reply and wakes the worker. Reply `skip` to stop automatic outreach and leave the question open locally. Use `status` to check the same worker session and worktree, the verification result, and the PR. Verify that the default branch head is identical to its pre-test SHA.

The replacement Sprite passed this gate with `--contact discord-channel` in the approved server channel. The linked reply selected `compact`, and the same worker resumed to publish a tested PR. [Verified PR #18](https://github.com/YashIIT0909/personal-agent-test/pull/18) · [Live evidence](PROGRESS.md#sprites-2-platform-verification)

To opt in to a server-channel message with SIP fallback, use `--contact discord-channel-then-voice`. For DM with SIP fallback, use `--contact discord-then-voice`. Use a new approved issue and idempotency key for a live fallback test. Leave the Discord message unanswered. After confirmed delivery and expiry without an on-time confirmation or `skip`, the agent can place one call during the allowed window. A failed or uncertain delivery leaves the local question open. Say the listed option or its number. The call transcribes the reply and saves a proposed choice only when the exchange is verified. Review the choice before explicitly confirming it.

```bash
personal-agent voice-review --clarification CLARIFICATION_ID
personal-agent voice-confirm --clarification CLARIFICATION_ID --choice CHOICE --confirm
```

Inspect the status and PR as in the Discord test. For the fixture suite without provider activity, run `PYTHONPATH=src python3 -B -m unittest discover -s tests -p test_outreach.py -v`.

## Phase 10 · Claude Code profile

Claude Code needs its own agent profile and state directory to keep session IDs scoped to their provider. Use the official Claude Code CLI and authorize your own account inside the Sprite. The adapter requires a version that supports `--restricted` and `--permission-prompts`. Managed workers can read and edit within their worktree. Independent tests still run through the existing Codex command sandbox, so both executables must be available. [Claude Code CLI reference](https://code.claude.com/docs/en/cli-reference) · [Claude Code terms and authentication](https://code.claude.com/docs/en/legal-and-compliance)

From a deployed source directory, run an authorized two-turn smoke test with a disposable local worktree:

```bash
PYTHONPATH=src python3 -B -m personal_agent.claude_smoke --choose concise
```

Install matching user skills by adding `--claude-skills` when running `install.sh` for your existing installation. Then make a separate Claude profile in the Sprite shell:

```bash
export PERSONAL_AGENT_CONFIG="$HOME/.config/personal-agent/claude.toml"
"$HOME/.local/bin/personal-agent" setup \
  --runtime claude --automatic --sprite-lease
```

For an initial session, start `"$HOME/.local/bin/personal-agent-service" --config "$PERSONAL_AGENT_CONFIG"` in another Sprite console. For detached acceptance, register it as a separately named process-only Sprite service using the same explicit config path. In an interactive Claude Code session started with `PERSONAL_AGENT_CONFIG` exported, use the same personal-agent skills to delegate an approved fixture. Wait for the clarification, explicitly answer it, then check the same worker session and worktree, verified result and PR. Keep the default profile selected when working with your existing Codex delegations.

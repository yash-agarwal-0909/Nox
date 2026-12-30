# Implementation handover

## Current phase

**Active development and live acceptance are Codex-first. Phases 0–6, 8, and 9 passed on the previous Sprite. Phase 7 (Discord) passed its manual Codex-backed test on the replacement Sprite. Phase 10 (Claude Code) is deferred.** The replacement Sprite passed the automatic Discord server-channel gate, its scheduled recheck is enabled, and its server-channel SIP fallback is configured. A live fallback call remains pending on the replacement. The complete specification is `hackmas-refined-personal-agent-spec.md`.

The versioned API identified the replacement as organization `alfredicestorm` and Sprite `personal-agent`. Use Fly inventory to confirm the target. References to `personal` and the old deployment paths below are historical evidence. The authorized integration repository is `YashIIT0909/personal-agent-test`. Use fresh delegations and clarification IDs from the replacement Sprite for live checks.

## Telnyx setup discovery on `personal/personal-agent`

- On 2026-12-30, the existing Telnyx connector was connected. GET requests returned 403 for verified numbers (list and saved caller lookup), Call Control applications (list and saved ID lookup), outbound voice profiles, SIP connections, credential connections, and telephony credentials. Owned phone numbers returned 200 with zero records on the first page. The restricted responses leave the corresponding account resources and application webhook defaults unverified.
- The installed receiver loaded the existing private voice settings and passed the HTTPS, unsigned callback rejection, and authenticated synthetic WebSocket media checks on the same Sprite with temporary state. The report returned `https_receiver_verified: true`, `public_media_verified: true`, and `dial_requested: false`. No live call, provider resource change, number purchase, or credential disclosure occurred.
- Documented the agent guided setup: reuse the saved values, discover and confirm candidates only where the connector returns them, derive and validate the callback from the Sprite, and ask for missing account values or the intended SIP address. Automatic discovery was performed as a diagnostic, and setup automation remains unimplemented. [Personal SIP setup](docs/sprites-2.md#set-up-personal-sip-calling)

## Browser frontend rebuild

- Rebuilt the landing, demo, execution, and setup pages in the visual language of the supplied template. The landing uses an original optimized ImageGen desk plate and an accessible, interactive SIP call sequence. The Discord illustration shows a linked confirmation, and the copy explains that automatic SIP fallback requires explicit opt-in and expiry after a delivered Discord message.
- Kept the existing Python bridge, public intake, owner policies, private socket, and orchestration. The owner dashboard now puts recorded Discord and SIP attempts in a dedicated section. The public demo reads real GitHub issues, preselects the example issue, and creates a durable request receipt. The setup guide includes connector discovery, Discord reply verification, and SIP confirmation commands. Removed the winter assets, cinematic code, and Node build dependencies after verifying the replacement. The supplied `source/` remains intact.
- All 118 tests passed with local socket support. Playwright MCP checked all four pages at 320, 390, and 1440 px, reviewed desktop and mobile screenshots, exercised the call sequence by keyboard, verified reduced motion, copied a setup command, fetched the live example `superfly/flyctl#6439`, submitted a request to a disposable inbox, refreshed the receipt, and confirmed anonymous owner API requests returned HTTP 401. An isolated owner fixture exercised authentication, Discord and SIP attempt display, and a browser-confirmed decision requeuing the original job.
- Review refinements moved the mobile illustration label above the phone, brought the call control higher, surfaced the selected example issue, and tightened mobile setup spacing. The browser rebuild was verified locally. A self-serve public execution path still requires a dedicated authorized runner and repository policy. The public example is for GitHub browsing and request intake. No public Sprite deployment, fresh live call, or new pull request was performed for this rebuild.

## Previous browser frontend (historical)

- Added a Christmas-themed landing page, live GitHub issue picker, delegation request receipts, an owner execution and clarification dashboard, and a reproduction guide. The original snow-globe illustration follows the supplied composition. Plain HTML, CSS, and JavaScript are served by a Python bridge from the project source directory. [Preview and owner setup](README.md#browser-workspace)
- The anonymous demo accepts a public repository URL, up to five open issues, and a prompt. A single issue can be loaded by number. Requests persist in an independent SQLite inbox and await a human operator. The owner instance binds to loopback and uses the existing allowlist, approved paths and test command, and same-user control socket. Browser answers reuse the agent's confirmation flow. Dashboard activity, dependency state, verification and PR links come from persisted agent records.
- All 118 offline tests passed using `PYTHONPATH=src python3 -B -m unittest discover -s tests -q` with local sockets enabled. Playwright MCP exercised live anonymous GitHub reads for `superfly/flyctl#6439`, example selection, issue lookup, request submission and refresh, and setup command copying. The test owner instance used disposable SQLite state and a local control service to exercise authentication, owner approval, clarification confirmation and requeue, dependency, failure and completion displays, PR link rendering, and reconnect after a network failure. Inspected desktop and mobile captures and checked layout widths between 320px and 1440px.
- The historical issue #17 and PR #18 require repository access. The public receipt reports the review outcome. Execution and clarification stay in the owner workspace. This browser work was verified locally. A deployed browser check against the replacement Sprite and a new live Codex run or automatic SIP call were outside this verification.

### Cinematic outreach landing page

- The landing headline leads with phone outreach. The opening illustration, the doorway passage, the delegation brief and the Discord/SIP story all lead to the existing demo. The example distinguishes a linked Discord confirmation from an opted-in fallback after a delivered message expires. A spoken reply stays a proposed choice until explicitly confirmed. The landing examples render in HTML and issue no application API requests.
- The original exterior is projected onto a Three.js mesh with authored depth for mountains, branches, the globe and the cabin. A perspective camera travels along a Catmull–Rom path. A separate arched mesh uses a close texture and pivots on its hinge to reveal a matching interior plate. The room and door use optimized ImageGen WebP assets with provenance beside them. This is a constrained view through an illustrated environment. The camera has no free-look mode.
- One GSAP ScrollTrigger reads native document scroll and drives both the camera and the illustrative phone states. Snow uses a single Three.js point field. It stops updating when the camera enters or the stage leaves the viewport. Desktop modules load during browser idle time. Mobile, reduced motion, WebGL failure, and disabled JavaScript retain the illustrated reading path with the live demo link.
- Frontend build pins GSAP 3.14.2, Three.js 0.183.2, and esbuild 0.25.12. The host serves prebuilt ES modules and still runs on Python alone. React, Drei, and a depth model would add dependencies to the existing HTML stack. A hand-authored depth surface, hinged geometry, and separate interior give direct control of the aperture and of content hidden in the exterior. [Rebuild commands](README.md#browser-workspace) · [ScrollTrigger](https://gsap.com/docs/v3/Plugins/ScrollTrigger/) · [PerspectiveCamera](https://threejs.org/docs/pages/PerspectiveCamera.html) · [CatmullRomCurve3](https://threejs.org/docs/pages/CatmullRomCurve3.html)
- All 118 offline tests passed with local sockets enabled. Playwright MCP checked the visual sequence in both directions, the five illustrative contact states, a refresh in the connected state, viewport resizing across the enhancement breakpoint, keyboard skip and the direct demo link. It also exercised the reduced-motion, blocked WebGL, WebGL context loss, and JavaScript-disabled paths. The exterior rendered no frames during the offscreen check. The landing made no contact, media, or app API requests during the sequence. The real GitHub picker loaded `superfly/flyctl#6439` and submitted a request to a disposable inbox. Setup copy and owner endpoint protection passed.
- The Impeccable motion review used matched 24-frame Playwright captures in normal and reduced motion. The review spotted overlapping door details during the close-up texture change. The final scene uses one detailed leaf throughout. Recaptures at the same forward and reverse scroll positions showed a single set of door details and preserved the view through the opening.
- The browser checks used local Chromium. Frame rate on physical devices and public deployment were outside this verification. The existing replacement Sprite SIP fallback still has no new live call verification.

## Sprites 2 platform verification

- **Verified in documentation and tooling.** Fly CLI v0.5.43 exposes automation list, create and inspection, endpoint registration and URL access settings, bounded leases, checkpoint list and restore, network policy show and set, and spend-limit show and set. The public SSH terminal reference loaded. The OpenAPI description downloaded with `Sprites-Api-Version: 2026-12-01` and identified itself as that version. [Fly CLI reference](https://docs.fly.io/flyctl/cmd/fly_sprites) · [Sprites 2 operator guide](docs/sprites-2.md)
- **Verified on the replacement Sprite through read-only metadata.** The versioned Sprite GET returned `backend: sprites_2`. The control service registration has a process and no network endpoint. A separate public `http` service exposes the voice receiver on 8080. The egress policy had zero rules and the spend cap was unset. The doctor reported the initially empty automation list as `missing`.
- **Implemented and tested offline.** Added a preview-first automation helper and host-side doctor check with exact schedule and exec validation. Explicit checkpoint creation takes the worker lock from a direct Sprite shell, and diffing requires an actual read-only mount. GitHub, Discord, Telnyx and Deepgram share internal gateway URL validation. The voice receiver's diagnostic route requires a per-run challenge. Egress and spend helpers preview by default. `PYTHONPATH=src python3 -B -m unittest discover -s tests -q` passed all 107 fixtures with Unix and loopback sockets enabled, including explicit all-day contact approval.
- **Guest and recovery checks passed.** With authorized compute, guest `sprite-env --help`, `connectors list`, and all four connector finds succeeded. Each returned a `http://sprite.internal/v1/gateway/` URL. Doctor verified the saved ChatGPT login, the authorized GitHub repo, and control socket readiness. The socket had mode `0600` and the Sprite user's UID.
- **Checkpoint and upgrade.** The approved one-shot registered service created checkpoint `v1` before upgrade, and Fly listed it with the requested comment. The service was unregistered after verification. The guest had no `/.sprite/checkpoints` mount after creation, so a read-only mounted diff was unavailable. The Phase 9 upgrade verifier reported a successful service restart and preservation of the existing job, session and PR. [Official checkpoint docs](https://docs.fly.io/sprites/concepts/checkpoints) · [Legacy mounts](https://docs.fly.io/sprites/sprites-1/concepts/checkpoints)
- **Contact and receiver checks passed.** The existing Discord recipient was configured for all-day contact in `Asia/Kolkata` with the default daily budget and cooldown. Doctor confirmed the all-day policy and connector transport. The existing voice URL passed HTTPS route verification, unsigned-callback rejection, and authenticated synthetic WebSocket media. The preflight requested no dial.
- **Recheck provisioned and verified.** A manual exec-automation run from the Sprite's cold state finished with exit code 0 at 09:18:51 UTC on December 29, 2026. The automation was then enabled on the 15-minute `Asia/Kolkata` schedule, and the host-side doctor reported `ready: true`. The Sprite was suspended before the first cron run. Fly recorded the scheduled and triggered timestamps at 09:30:00 UTC and completion with exit code 0 at 09:30:02 UTC.
- **Automatic Discord DM gate reached a blocker.** Issue #17 was delegated in Discord-only mode and reached the manager-reviewed clarification `28dd7c19325a40279a6d709aec9e629f` in worker session `01a2c119-6e44-78c3-b11e-fa6c2a4ed28b`. The built-in Discord connector authenticated the bot with HTTP 200 for `GET /api/v10/users/@me`. It returned HTTP 403 with “endpoint is not supported by the Discord connector” for `POST /api/v10/users/@me/channels`. There was no delivery row for the fixture. The worker was awaiting clarification, and `main` stayed at `62b250844b81eab81d36587afc49a139f93dad51`. A gateway DM on this deployment requires a Custom API connector with the DM routes. [Test issue #17](https://github.com/YashIIT0909/personal-agent-test/issues/17) · [Custom API connector setup](README.md#phase-7--discord-text-clarification)
- **Server-channel alternative.** The built-in connector passed through Discord's HTTP 404 `Unknown Channel` response for a nonexistent channel's metadata, post, and history routes. The explicit `--contact discord-channel` mode binds the approved channel and recipient to each delegation. All 109 offline fixtures passed, including sending and linked-reply authorization and rejection after a channel change. Checkpoint `v2` preceded the channel-mode upgrade, and the upgrade verifier preserved both existing jobs.
- **Automatic server-channel gate passed.** After the configured cooldown elapsed, delegation `4fda09079d48471a8b80fd9a6ef906e3` for issue #17 posted to the approved `#general` channel through the built-in connector. The developer's linked reply confirmed `compact` for clarification `b592f6f0da114ef38b5ceda3c732fe5e`. The original worker session `01a2c124-77d9-7e23-bcdb-d31122f01a5c` resumed in the same worktree, independently verified the selected value, and published commit `0e2ec54924344e2038c03f30bc909c9795751df0` as PR #18. The post-test `main` tip was still `62b250844b81eab81d36587afc49a139f93dad51`. [Discord test message](https://discord.com/channels/1587329705479245958/1587329706120716401/1587403612987068482) · [Verified PR #18](https://github.com/YashIIT0909/personal-agent-test/pull/18)
- **Server-channel SIP fallback configured.** Checkpoint `v3` preceded installing `aiohttp` 3.14.5 in the production environment and upgrading the agent. The upgrade verifier preserved all three existing jobs. An explicit `--contact discord-channel-then-voice` delegation now binds `#general`, the saved Discord user, and the saved SIP destination. The developer approved all-day availability in `Asia/Kolkata`. The defaults allow at most one call per day and retain the existing cooldown. All 112 offline fixtures passed, including timeout-driven fallback and linked `skip` handling. Live verification confirmed production readiness, the approved channel, Telnyx and Deepgram discovery, and HTTPS and synthetic media. It verified `voice-test.toml` byte-for-byte and reported `dial_requested: false`. [SIP fallback usage](README.md#verify-an-opted-in-delegation)
- **Documented error cases.** Guest checkpoint creation through HTTP exec returns `409`, guest egress writes return `403 network_policy_read_only`, Sprites 1 spend-limit writes return `403`, and guest create or fork needs a service grant. These failure paths were not invoked. Restore, policy and cap changes, and forking require operator action. [Troubleshooting](https://docs.fly.io/sprites/sprites-2/troubleshooting) · [Deferred fork design](docs/sprite-forks.md)

## Codex operator workflow and recovery

- `report` assembles PRs, test verification, open questions, and confirmed decisions for a delegation. Explicit job controls pause, resume, cancel, and reprioritize existing jobs. In-flight actions apply at safe checkpoints. An interrupted publication is reconciled against GitHub before applying a pending action.
- The automatic supervisor rechecks work while awake and persists bounded backoff for transient GitHub failures and safely resumable timeouts. The replacement Sprite's `personal-agent-recheck` exec automation invokes `wake --wait` for checks while asleep.
- Owner-confirmed project decisions are available to manager and worker prompts as repository-scoped context. The CLI supports temporary contact snoozes, deletion of automatic voice receipts, and non-forced cleanup of clean worktrees for reverified PRs. All 96 offline tests passed with local sockets enabled. [Operator commands](README.md#manage-an-existing-delegation) · [Timed rechecks](README.md#recheck-a-sleeping-sprite)

## Automatic outreach implementation and gate

- Discord now defaults to Fly connector discovery and uses the Sprite's internal gateway for opening DMs, sending prompts, and reading replies. The connector supplies authentication. Existing direct-bot settings require an explicit `transport = "direct"` to use that path. All 99 offline fixtures passed with local sockets enabled. The replacement Sprite's live check will verify the new gateway transport and the same reply-to-worker flow. [Discord connector setup](README.md#phase-7--discord-text-clarification)
- The service detects a persisted `awaiting_answer` blocker after manager review. An explicit `--contact discord` or `--contact discord-then-voice` on the delegation binds contact to the configured recipient. Job status reports delivery, deferral, and confirmation state. Previous delegations and new delegations without explicit opt-in use the local answer flow.
- The deterministic policy enforces the profile's time zone, quiet hours, per-channel daily budgets and cooldown, one attempt per job per channel, and a 24-hour question lifetime. SQLite retains attempts and provider rate-limit delays across restarts. Discord accepts a linked reply from the configured user. `confirm N` applies the selected option, while `skip` ends outreach and keeps the blocker open for a local answer. Explicitly authorized SIP fallback requires a confirmed DM delivery and a verified expired reply window. A recognized spoken choice stays pending until explicitly confirmed.
- The outreach thread shares the Sprite lease with the worker supervisor during active reply collection and calls. Deferred contact resumes when the Sprite next wakes. All 87 local tests passed with Unix and loopback sockets enabled. The 13 outreach fixtures cover restart recovery, quiet hours, budgets, opt-in and recipient checks, duplicate prevention, and confirmation. The live gate uses a fresh approved issue for each enabled channel and checks exact worker resumption, independent tests, a verified PR, and the default-branch baseline. [Setup and acceptance commands](README.md#automatic-clarification-outreach)

## Phase 10 implementation and deferred gate

- The Claude Code adapter uses the official authenticated CLI, structured stream output, exact UUID resumption, bounded process I/O, cancellation and usage-limit handling. Automatic workers use restricted file tools. Manager turns have no built-in tools. Independent tests continue through the existing Codex command sandbox. The separate Claude profile has its own SQLite state, and legacy Codex session state cannot be opened under the Claude runtime. The installer can optionally install the matching user-level Claude skills.
- Fixture tests checked start, structured output, exact resume, signed-out handling, mismatched session rejection, usage limits and provider-scoped state. See the [Claude Code CLI reference](https://code.claude.com/docs/en/cli-reference) and [legal and authentication guidance](https://code.claude.com/docs/en/legal-and-compliance).
- The Sprite reported Claude Code `2.1.286`, and the deployed adapter verified all required CLI capability flags. The five Claude skills were installed in the Sprite user's Claude skill directory and verified present. The official CLI is signed out. No Claude model turn or live Claude-backed GitHub job has been run on the Sprite. After authorized CLI sign-in, use `PYTHONPATH=src python3 -B -m personal_agent.claude_smoke --choose concise` from the currently deployed source listed below. Then follow the [Claude Code profile instructions](README.md#phase-10--claude-code-profile) for one approved issue, a persisted clarification, exact worker resumption, and a verified PR.

## Phase 7 implementation and live gate

- The opt-in Discord path sends one DM on explicit `discord-send ID --send`. The `discord-receive ID` collector requires a reply from the configured developer in that DM, tied to the exact bot message, with an explicit `confirm N`. SQLite records the delivery, expiry and selected reply across process restarts. Expired, unauthorized and duplicate replies cannot cause another worker transition. The existing control API owns answer application and supervisor wake-up. A failed or uncertain send leaves the existing text and explicitly authorized phone paths available. [Discord DM API](https://docs.discord.com/developers/resources/user#create-dm) · [Discord message API](https://docs.discord.com/developers/resources/message#get-channel-messages)
- On the replacement Sprite, the Codex control service and GitHub checks passed. The Discord config had mode `0600` and belonged to the Sprite user. The first live check queued issue #15 as delegation `4a1ffb4fb5d945e3a979b4f3079f40e6`. The worker `01a2c04c-a17d-79f3-938a-af1ed8380023` opened clarification `968627d94b3649ffbd518d6e1f497b10`. Discord accepted the bot DM as message `1587343525668851826`, and the developer confirmed receiving it. An unlinked confirmation from the authorized user left the worker paused. [Fixture issue #15](https://github.com/YashIIT0909/personal-agent-test/issues/15)
- The developer replied to the bot's message and confirmed `detailed`. The collector returned `confirmed`, then `already_confirmed` on a second collection. The manager confirmed the saved answer. The original worker resumed in the same worktree with run `52e0400581c04253b1cb6ddfd698902e`. The independent command verified that `default_discord_summary_style()` returns `detailed`. PR #16 matched commit `91ee96000648cc767da1ce4394e443b4ac0d9933`, and the default branch stayed at the baseline `62b250844b81eab81d36587afc49a139f93dad51`. [Verified PR #16](https://github.com/YashIIT0909/personal-agent-test/pull/16)

## Verification and deployment for Phases 7 and 10

- All 74 fixtures passed locally with socket access and on the Sprite at `/home/sprite/.local/state/personal-agent/phase9/5c3440c00e7342fdaf078df64414cb05`. Coverage includes Discord authorization and expiry, Claude session handling, opt-in skill installation and removal, and the existing voice and socket checks.
- The installed source is `/home/sprite/.local/state/personal-agent/phase9/efbf066e2fee47a5b83d67c51d861e93`. Its upgrade restarted `personal-agent-0302c3ae2122`, preserved three jobs with their session and PR fields, and reported no runtime hold. The default installation continues to use the existing Codex profile.
- After the upgrade, issue #14 still had the same clarification and worker session and was waiting for the developer to confirm `concise`. The successful voice receipt can be confirmed with the existing Phase 8 command. No new call is needed.

## Phase 9 implementation and gate

- On restart, the supervisor acquires the worker lock before pausing abandoned jobs and preserving their session and worktree. Worker and test subprocesses inherit the lock, so an in-flight process can finish before another worker is dispatched. Other eligible jobs can then continue. A pending blocker assessment remains eligible after restart, and a job with a verified commit can reconcile a transient GitHub publication failure without rerunning the worker.
- Authentication and usage-limit holds persist across restarts. `personal-agent wake --after-runtime-recovery` releases the automatic queue after the operator resolves the provider issue. Interrupted jobs stay paused for inspection. PR bodies record verification while the exact approved test command remains in local job state.
- All 66 local tests and all 66 staged Sprite tests passed. Recovery fixtures exercised a killed dispatcher with a surviving subprocess, independent queued work after an interruption, pending blocker assessment, deduplicated publication, and a provider limit that survived restart. The process and provider failure cases used isolated fixtures.
- Deployment `phase9/3adc435e14a24fe29d596375783d189c` upgraded and restarted the existing registered service `personal-agent-0302c3ae2122`. The live verifier returned `phase9_service_verified: true`, `service_restarted: true`, two preserved jobs, and no active runtime hold. The post-restart Phase 8 verifier found the identical worker, resume run and PR, and verified the same default-branch SHA. [Verified PR #13](https://github.com/YashIIT0909/personal-agent-test/pull/13)
- PR #13 had been published by the earlier release, which copied the test argument vector into the description. Its body was updated and verified through GitHub with a change summary and the focused test results for the existing commit. Future PR bodies list the files from the verified commit and report verification. The publisher tests check that neither the argument vector nor the inline test source appears in the body. All 66 tests passed locally and on the Sprite. The running service was verified against release source `phase9/243317af1d224dc7b70f93d1e5885cb9`. Upgrade verification now waits for a new service instance when the registered revision changes. [Updated PR #13](https://github.com/YashIIT0909/personal-agent-test/pull/13)

Run `bash scripts/sprite_phase9.sh personal personal-agent --verify` to reproduce the isolated suite. Run the same script with `--install` to upgrade an idle installation and verify preserved job state.

## Phase 8 implementation and gate

- A follow-up manual Linphone test verified full-sentence choice recognition on issue #14. The original matcher left “keep it concise” unresolved. The updated receiver passes the complete Deepgram transcript to an ephemeral Codex turn when the literal matcher cannot resolve it, validates the proposed choice, and retains explicit confirmation. The prompt audio budget increased from 12 to 20 seconds within the 30-second call. The `concise-retry` attempt captured 26.12 seconds of PCMU audio and returned `recognized_choice: concise`, `sip_exchange_verified: true` and `confirmation_pending: true` for clarification `5fcdc6509f1f4f8bafc17a9dd3787831`, job `fa3aa6b92f594ac08f120d0d97c147c8` and worker session `01a2bfce-692d-7ae3-b7e9-97b9c17906d3`. The user's report verifies recognition. Confirmation, resumption and PR publication for issue #14 are pending. [Manual issue #14](https://github.com/YashIIT0909/personal-agent-test/issues/14)

- `scripts/sprite_preflight.py --voice-only` discovers the Telnyx and Deepgram gateways and checks the Telnyx Call Control application-list endpoint without processing audio. Both connectors now report `connected` on the existing Sprite. Telnyx advertises `/v2/calls`. Its application-list GET returned `403`, and the available policy metadata did not identify the cause. Deepgram's authentication and model metadata GET requests also returned `403`. Its advertised speech operations succeeded. [Fly.io connector discovery](https://docs.fly.io/sprites/sprites-2/connectors)
- `--deepgram-smoke` sends a fixed test phrase to Deepgram synthesis and submits the generated raw mono 8 kHz µ-law audio back for transcription. The live Sprite run matched the phrase. Both requests returned HTTP `200`. The audio was 2.32 seconds, synthesis took 770 ms, and transcription took 30 ms. The script kept the audio and transcript in memory. This verifies Deepgram's processing of a format Telnyx supports for streaming. Playback, capture, and latency over a SIP call remain pending. [Deepgram audio formats](https://developers.deepgram.com/docs/tts-media-output-settings) · [Telnyx streaming codecs](https://developers.telnyx.com/docs/voice/programmable-voice/media-streaming)
- `src/personal_agent/telnyx_webhook.py` verifies signatures against the Telnyx account's public key before parsing the raw callback. It checks a five-minute timestamp window, bounds the request size, and returns just the call correlation fields. It uses OpenSSL on Linux and keeps the callback bytes in memory. Three fixture tests passed on the Sprite, covering valid and modified payloads, stale or future timestamps, missing signatures, oversized bodies, and malformed signed events. The full local suite passed all 55 tests, including the Unix socket tests. The validator still needs to be connected to a webhook receiver that persists and deduplicates event IDs. [Telnyx webhook verification](https://developers.telnyx.com/docs/development/api-fundamentals/webhooks/receiving-webhooks)
- The developer created `~/.config/personal-agent/voice-test.toml` on the Sprite. The file permissions were set to `0600`. The smoke test accepts a configured SIP address with or without the `sip:` prefix. The old webhook on port 8080 was stopped to run the temporary signed receiver.
- `scripts/sprite_phase8.sh` deploys the receiver with a private aiohttp environment. `--test` runs receiver fixtures, `--preflight` checks the existing HTTPS callback and media route, and `--dial` attempts one expressly approved SIP call. SQLite retains signed event IDs and call metadata and deduplicates repeat delivery. The WAV prompt and inbound audio stay in memory. All 59 local tests and all four Sprite receiver fixtures passed. The live preflight passed and proved the receiver rejected unsigned HTTP callbacks and WebSocket upgrades.
- The authorized SIP attempt began at `2026-12-28T12:57:41.847653Z`. Telnyx accepted the dial and delivered signed `call.initiated` and `call.hangup` events 0.920 seconds apart. There was no `call.answered` event, prompt fetch, audio, or transcript. The read-only call status returned HTTP `200` with `is_alive: false`. The scoped event history request returned `403`, leaving the hangup reason unknown. The developer confirmed that a phone number is wired to the webhook. This attempt targeted the configured Linphone SIP address. No follow-up call was placed. [Telnyx call flow diagnostics](https://developers.telnyx.com/docs/voice/webrtc/troubleshooting/debug-in-the-portal)
- For a second, separately requested call, the developer confirmed Linphone was registered and ready. The installed service had zero questions awaiting answers, so the agent asked a project question about whether future spoken answers should be confirmed by text or during the call. Telnyx accepted the dial at `13:20:13 UTC` and reported answer at `13:20:20 UTC` on December 28, 2026. Its signed playback events confirmed the prompt played for 8.94 seconds. The media fork stopped about 180 ms after it started. The call reached the configured 30-second limit with no inbound audio and no transcript. The receiver now reports the authorized stream's handshake or frame outcome to help diagnose the next test.
- The developer confirmed they heard the question and said “call.” The original media fork had stopped about eight seconds before playback, so hangup timing did not cause that failure. A separately approved diagnostic call at `13:28 UTC` reached the authenticated WebSocket and reproduced the failure as `unexpected_media_format`. The receiver closed the stream before playback and the call stayed connected until the 30-second limit. The exact rejected format was unavailable in that run.
- The receiver now verifies an authenticated synthetic audio frame through the public Sprite route and requests that Telnyx open the media connection before ringing. It accepts mono 8 kHz PCMU and PCMA, normalizes numeric metadata, selects the matching Deepgram encoding, and reports the offered codec, sample rate and channel count. The authenticated public WebSocket preflight, all 60 local tests, and all five Sprite receiver fixtures passed. [Telnyx streaming codecs](https://developers.telnyx.com/docs/voice/programmable-voice/media-streaming) · [Deepgram encoding options](https://developers.deepgram.com/docs/encoding)
- The approved codec verification call returned `sip_exchange_verified: true`. Telnyx delivered signed answer, streaming, playback and hangup events. The authenticated WebSocket carried 20.26 seconds of mono 8 kHz PCMU audio. Deepgram recognized “call,” matching the developer's stated reply. The call ended at the configured time limit, and the receiver kept the audio in memory. The earlier provider metadata was unavailable, so the exact representation that triggered the former format check remains unknown.
- Voice capture can now read a persisted, manager-assessed clarification through the private control API. It enumerates the approved options, rejects ambiguous responses, and saves only the proposed option with the clarification, job and session IDs in an owner-only receipt. An explicit confirmation sends that exact choice through the existing answer API. The initial acceptance path confirms through the CLI after the call. The worker remains blocked while the receipt awaits confirmation. All 62 local tests and seven Sprite fixtures passed, including scope checks, duplicate confirmation, and withholding the answer until confirmation. Ten more Sprite worker fixtures passed with temporary Git repositories, including a test that applies the receipt and resumes the exact original simulated worker.
- `scripts/sprite_phase8.sh` now prepares an approved GitHub clarification fixture, calls for the specific blocker, confirms the recognized answer, and verifies the original worker's resumption and PR. Live acceptance requires an approved test issue, a separately approved call, and explicit confirmation of the recognized option. The Phase 5 text workflow is already verified.
- The developer approved the GitHub fixture. The installed Sprite service created issue #12, queued delegation `2f4d9e3e1f3444738f70adb8525c407e`, and paused worker `01a2bcf3-63bb-7390-b2d5-9643c34df8fe` for clarification `5740a5af49444bcb8770316fdf4a108e`. The manager asked whether the default review summary should be concise or detailed. The default-branch baseline is `62b250844b81eab81d36587afc49a139f93dad51`. [Fixture issue #12](https://github.com/YashIIT0909/personal-agent-test/issues/12)
- The separately approved call read the persisted question, streamed 22.7 seconds of mono 8 kHz PCMU audio, and recognized “detailed.” The receiver saved a receipt for the original clarification, job, and worker session. The developer explicitly confirmed “detailed” through the CLI review path.
- `phase8_verified: true`. The service resumed the original worker `01a2bcf3-63bb-7390-b2d5-9643c34df8fe` in the same worktree with run `36ef8258b21143948d7c81a26d4f5897`. The manager confirmed the saved answer. The independent test verified the detailed default, the PR matched the worker’s commit, and the default branch stayed at the baseline. [Verified PR #13](https://github.com/YashIIT0909/personal-agent-test/pull/13)

## Phase 6 implementation and gate

- `install.sh` and `uninstall.sh` use a user-level installer with an offline venv, versioned source releases, ownership checks for commands and skill files, SQLite migration backups, and an identifiable managed block in the active global Codex instructions file. The installer detects an existing active `AGENTS.override.md`. It registers one uniquely named process-only service with `--register`. The service runs under the current Sprite user and uses the saved logins. Uninstall retains configuration, state, release files, and user-edited skills.
- The CLI adds `setup`, `doctor`, `list`, and `wake`, and accepts approved policy JSON with a delegation. The submission stores policy and jobs atomically. The service wakes a serial background scheduler when a new approved delegation or confirmed answer arrives. The scheduler uses a ten-minute Sprite lease while processing, renews it every five minutes, releases it on completion, and records both timestamps. Policy files still control paths, tests, and prerequisites. External prerequisite changes are rechecked on a user-triggered `wake` or the next service start.
- Five globally installed skills cover explicit approval and delegation, issue planning, status, clarification, and manager behavior. They call the private local CLI. Existing Codex and project instructions remain in place. The model receives the approved task policy and existing saved credentials stay in their original CLI stores.
- `PYTHONPATH=src python3 -m unittest discover -s tests -v` ran 48 tests in the managed coding sandbox. Forty-five passed and the usual three Unix-listener process tests were skipped. New tests ran an actual offline venv installation, reran it, verified selective uninstall and preservation of an existing override, rejected an unowned command, validated policy before enqueueing, and exercised the background scheduler and mocked lease lifecycle. Compilation, installer and deployment shell syntax, and `git diff --check` passed.
- Source-only deployment from the managed sandbox failed at Fly organization lookup. The developer ran the `--demo` route successfully from their normal terminal. Deployment `/home/sprite/.local/state/personal-agent/phase6/54be05eab11a4504b5fe5f1aded7fe13` installed and registered `personal-agent-0302c3ae2122`. Reinstallation returned the same service and `reinstall_verified: true`. Doctor confirmed Git, Codex `0.159.2` with saved ChatGPT login, `sprite-env`, the ready control socket, and `YashIIT0909/personal-agent-test`. The fixture created issue #10 and a clean `codex-demo-workspace` under the deployment directory. Its default-branch baseline is `62b250844b81eab81d36587afc49a139f93dad51`. The developer subsequently ran the Phase 6 verifier for delegation `68cff50622764910b65c17e69e2226eb` and reported `phase6_verified: true`.

- The live verifier confirmed issue #10 reached `pr_created`, the approved `test_priority_tag.py` suite passed, the PR matched head `6d0a35bb5043ce54b00d5ff0c9763c5cb81bfe23`, and the default branch stayed at the original baseline. The separate manager and worker sessions were `01a2bc49-1dad-7cc0-bc04-f54000a00c3a` and `01a2bc49-2e12-78c0-87db-bc1a875bf1b9`. The Sprite lease was acquired at `10:53:57.359785 UTC` and released at `10:54:23.960412 UTC` on December 28, 2026. The returned receipt identifies the delegation. The verifier output confirms completion before its status check, but does not log the original terminal disconnect time. [PR #11](https://github.com/YashIIT0909/personal-agent-test/pull/11)

### Reproduce Phase 6 from the local project directory

If repeating the original demo with its existing fixture, open the Sprite console from the normal terminal with `fly sprites console -o personal -s personal-agent` and run:

```bash
cd /home/sprite/.local/state/personal-agent/phase6/54be05eab11a4504b5fe5f1aded7fe13/codex-demo-workspace
codex
```

Ask which personal-agent skills are loaded, then enter the live test prompt below. Use the normal approval prompt if the installed CLI invocation needs access to the private socket. Capture the delegation ID and close Codex and the Sprite console after the receipt.

> Delegate issue #10 in YashIIT0909/personal-agent-test to my personal agent for background work. Open a reviewable PR. I approve changes only to scripts/priority_tag.py and tests/test_priority_tag.py. The approved independent test is python3 -B -m unittest discover -s tests -p test_priority_tag.py -v. This issue is independent. Return the delegation ID as soon as it is queued.

```bash
bash scripts/sprite_phase6.sh personal personal-agent YashIIT0909/personal-agent-test --verify DELEGATION_ID
```

The verifier waits one minute before opening a new Sprite connection. Expect `phase6_verified: true`, a real PR, distinct manager and worker UUIDs, unchanged default branch, and lease acquisition and release timestamps. Record the natural-language acknowledgement, user disconnect, and verification result before advancing. If the installed service fails, use its printed name with `fly sprites services status` and `fly sprites services logs` from the normal terminal. Preserve the source release and state for diagnosis.

## Phase 5 implementation and gate

- A worker can return `needs_clarification` with a structured question, options, context, recommendation and consequence. SQLite correlates the blocker to the active job and worker session. Before accepting a reply, the original manager session assesses the blocker and presents a concise question. The worktree and base commit are retained while the job waits.
- The private control API accepts explicitly confirmed choices only for the matching clarification, job, and session. It rejects an ambiguous choice or a conflicting replay. A duplicate confirmation of the same choice returns the stored answer without repeating the transition. The original manager session checks that its interpretation matches the literal human choice. The supervisor then resumes the exact worker UUID, checks its worktree and base, records the resume run ID, and independently tests the chosen behavior before publishing.
- `PYTHONPATH=src python3 -m unittest discover -s tests -v` ran 44 tests in the coding sandbox. Forty-one passed, and the three Unix socket process tests skipped for the previously observed bind restriction. The new tests exercised durable blocker routing, rejected wrong IDs, ambiguous and conflicting responses, exact manager confirmation, and worker resume in the same real temporary Git worktree with verification of the chosen value. Compilation, script syntax, and whitespace checks passed.
- The coding sandbox's source-only deployment attempt failed before upload at Fly organization lookup. The developer then ran `bash scripts/sprite_phase5.sh personal personal-agent YashIIT0909/personal-agent-test --demo` successfully. Deployment `phase5/3ccee6fee1b961cd/73e0353edc5e41f69d85d16773258fd8` created issue #8 and delegation `14f820be409c494581db8afb01163230` with job `3075adfa7c6a43c89167b88c49120c6c`. Manager `01a2bc09-fac1-77a1-be24-ac5df9f4e68e` presented clarification `e533f3de5f70444584a8eabb82e751be` for worker `01a2bc0a-1015-7d70-8b43-f659348960f9`. The worktree is `/home/sprite/.local/state/personal-agent/phase5/3ccee6fee1b961cd/state/jobs/3075adfa7c6a43c89167b88c49120c6c/worktree`. The report showed `awaiting_answer`, options `email` and `in-app`, and a null choice and confirmation time. The live blocker gate passed.
- The developer then supplied `in-app` through the live answer command. Deployment `phase5/3ccee6fee1b961cd/6623b257372c4600a4d3dae9117d2b02` accepted the answer and resumed the original worker UUID `01a2bc0a-1015-7d70-8b43-f659348960f9` in the same worktree with new run ID `ed9eb81414ce4a20b42390da46feb88f`. The manager UUID was unchanged. The independent verification command checked that the implementation returns `in-app` and ran its unittest. Commit `9c94ee8d9534a52b3e18ae1f9861260bd5107766` was published, and `main` stayed at `62b250844b81eab81d36587afc49a139f93dad51`. The report returned `text_clarification_verified: true`. Phase 5 acceptance passed. [Verified PR for issue #8](https://github.com/YashIIT0909/personal-agent-test/pull/9)

### Phase 5 answer command used for the live gate

The developer ran this command from the normal terminal against the saved IDs:

```bash
bash scripts/sprite_phase5.sh personal personal-agent YashIIT0909/personal-agent-test \
  --answer e533f3de5f70444584a8eabb82e751be \
  --job 3075adfa7c6a43c89167b88c49120c6c \
  --session 01a2bc0a-1015-7d70-8b43-f659348960f9 --choice in-app --confirm
```

The fixture only returns a notification-channel string. The live evidence for both steps is above.

## Phase 4 implementation and gate

- `personal_agent.backlog` uses a separate read-only Codex manager session. It reads approved issue metadata, validates that the proposed order covers precisely the delegated issues, rejects dependency cycles and unknown references, and preserves explicit developer dependencies and priorities. SQLite stores the approved path and test policy, manager UUID, and validated schedule. A repeated run uses the stored schedule. An interrupted scheduling turn with a saved session resumes that session explicitly.
- A shared worker lock bounds active workers to one. Eligible jobs use the verified Phase 3 worker path. A prerequisite PR must be merged and its merge commit must be reachable from the intended repository default-branch tip. The worker confirms that tip before coding when a dependency was released. A job waiting on an open PR has no worker session. The report includes durable status, verified tests and PRs, manager and worker sessions, and start and finish timestamps. An interrupted running worker requires operator review before the backlog can restart. This phase runs through an explicit one-shot command. Installer and detached execution integration remain Phase 6 work.
- `PYTHONPATH=src python3 -m unittest discover -s tests -q` ran 42 tests. Thirty-nine passed and three Unix-listener tests were skipped in the managed sandbox. The seven new tests cover approved priorities, invalid references and cycles, GitHub merge ancestry, held dependencies, serial execution, manager recovery, and stop behavior for usage limits or interrupted workers. Source streaming, compilation, all Sprite script syntax checks, and `git diff --check` passed locally.
- Source-only deployment of Phase 4 to `personal/personal-agent` was attempted with `--deploy-only`. The managed sandbox blocked Fly before upload at organization lookup. No Phase 4 issues or PRs have been created from this session. The live gate needs an approved set of two independent issues and a dependent issue. `--demo` explicitly authorizes creating or reusing three fixture issues for label normalization, branch display names, and a label-prefix helper dependent on label normalization.
- The developer ran the Phase 4 demo successfully from their normal terminal. Deployment `phase4/3ccee6fee1b961cd/54a2b271f97a466792997b4129ab3753` created delegation `a8765424a7214a6eb465f57db2620610` with manager `01a2bbca-bee7-7831-aabc-7945ad657182`. Issue #3 finished before #4 started. Each had a distinct Codex session, branch, worktree, and passing test command. Issue #5 stayed `waiting_dependency` on #3 with no worker session or start timestamp. The default branch remained `62b250844b81eab81d36587afc49a139f93dad51`. Output reported `durable_backlog_verified: true`. Phase 4 acceptance passed. [PR for issue #3](https://github.com/YashIIT0909/personal-agent-test/pull/6), [PR for issue #4](https://github.com/YashIIT0909/personal-agent-test/pull/7)

### Reproduce Phase 4 from the local project directory

For the approved fixtures, run from the normal terminal with the existing Fly login:

```bash
bash scripts/sprite_phase4.sh personal personal-agent YashIIT0909/personal-agent-test --demo
```

For existing approved issues, pass `--policy /path/to/approved-policy.json` instead. The JSON policy is keyed by the three issue numbers and supplies `paths`, exact test argv in `test`, and `depends_on`. Use empty dependency lists for the two independent issues and explicitly name the prerequisite for the held issue. Keep the relevant prerequisite PR open during the gate. Expect `durable_backlog_verified: true`, two verified PRs, distinct worker sessions, worktrees and branches, a separate manager UUID, and one `waiting_dependency` job with no worker session. The script checks that the worker timestamps do not overlap and the default branch tip stays stable. Record the evidence before starting Phase 5.

## Phase 3 implementation and gate

- GitHub connector discovery validates the Sprite-internal gateway and reads the exact approved repository and open issue. The publisher checks for an existing PR by head before creating one, reconciles a failed create response, and verifies the open PR's repository, branch, default base, and exact commit. Connector writes remain unverified in the existing Sprite until this gate runs.
- The one-shot worker claims an approved queue item, makes a worktree on a unique issue branch from the actual default branch, and records the Codex session when it arrives. It requires a structured completion, checks changed paths against the operator's explicit scope, commits the changes, and runs the operator-approved test argv independently in the Codex command sandbox. It publishes only a clean verified commit. Git uses the existing `https-gh` credentials demonstrated in Phase 0. The branch push is creation-only and excludes tags and submodules. Auth or usage failures pause the job. A failed verification keeps the worktree and blocks publication.
- The database migration preserves Phase 1 state and adds worktree, session, commit, test, and PR fields. A retry of `ready_for_pr` reuses the verified worktree and branch without rerunning the model. An interrupted `running` job requires operator review in this phase. The manager and autonomous backlog processing remain Phase 4 work.
- `PYTHONPATH=src python3 -m unittest discover -s tests -q` ran 35 tests. Thirty-two passed, and the same three Unix socket tests were skipped in the managed coding sandbox. The new tests use real temporary Git repositories and SQLite to check isolated branches, a stable remote default branch, failed test and scope rejection, migration of older jobs, PR verification and reconciliation, and demo-issue deduplication. The fixture connector and fixture Codex output establish local behavior only. The transport bootstrap was tested by streaming and extracting the source archive locally. Compilation, all Sprite script syntax checks, and `git diff --check` passed.
- The initial source-only deployment from the managed sandbox failed before upload at Fly organization lookup. The fixture is a two-file GitHub issue-reference parser and unit tests. `--demo` on the normal terminal authorizes creating or reusing that one issue. An existing issue can also be used with explicit paths and test argv.
- The developer approved the demo by running `bash scripts/sprite_phase3.sh personal personal-agent YashIIT0909/personal-agent-test --demo`. Deployment `phase3/3ccee6fee1b961cd/eb76cf60ccaa44858130b70e4fa3e2c2` used the live GitHub connector for issue #1 and PR #2. Job `7fea13edc4f54e0b971820f40e85fbc2` ran in its own worktree and branch with Codex session `01a2bbae-f2dd-78c3-88a2-9dc2088b2964`. The independent focused unittest exited successfully on commit `dbeca5113473f804ea026ee2501c1a70d1c169fb`. `main` stayed at `62b250844b81eab81d36587afc49a139f93dad51`. The report returned `single_worker_verified: true`. Phase 3 acceptance passed. [Verified PR](https://github.com/YashIIT0909/personal-agent-test/pull/2)

### Reproduce Phase 3 from the local project directory

Run the local tests from a normal terminal. If authorizing the fixed demo issue, run:

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v && \
  bash scripts/sprite_phase3.sh personal personal-agent YashIIT0909/personal-agent-test --demo
```

For an existing approved issue, run:

```bash
bash scripts/sprite_phase3.sh personal personal-agent YashIIT0909/personal-agent-test \
  --issue ISSUE_NUMBER --allow-path path/to/file --allow-path tests/path/to/test \
  -- python3 -B -m unittest discover -s tests -v
```

Replace the placeholders and example verification command with those authorized for that issue. A passing run must return `single_worker_verified: true`, one actual PR URL, a session ID, a verified commit SHA, and the test argv. The runner checks the same default-branch tip before and after. Record the result here before Phase 4. If publication failed after verification, rerun with the same issue and test argv to reconcile the existing branch. If a job is `failed`, `paused`, or stuck in `running`, inspect its preserved worktree and `last_error` before authorizing another attempt.

## Phase 2 implementation and gate

- `src/personal_agent/adapters/codex.py` invokes the official CLI with argv arrays, its normal home and session configuration, the built-in OpenAI model provider, and the saved ChatGPT login. It strips API-key and Codex access-token overrides from subprocesses. Prompts go through stdin. It enforces the selected shell sandbox and omits `--ephemeral` so the conversation can be resumed. It passes `--output-schema` when the installed CLI advertises the flag for the operation, and the smoke test independently validates the final JSON.
- The adapter captures `thread.started` before the turn completes, requires the expected UUID on resume, and returns bounded final output and usage metadata. A zero exit without a completed structured turn is a failure. JSONL and diagnostic logs are bounded, and raw model and provider error text stay out of failure reports. Rate limits, authentication failures, timeouts, cancellations, and other errors are classified without retrying a turn automatically. Nonblocking pipe reads and a separate process group bound turn handling and allow cancellation and cleanup. Setting `runtime = "codex"` in the TOML config enables saved-login diagnostics through service health. Scheduling remains a later phase.
- `PYTHONPATH=src python3 -m unittest discover -s tests -v` ran 26 tests in the coding sandbox. Twenty-three passed and the same three Unix-listener tests from Phase 1 were skipped because the sandbox denies binding. All seven new Codex fixture tests passed, including early session capture, exact resume, malformed and oversized output, usage limits, timeout, cancellation, and the complete three-turn probe against a local fixture executable. The local official CLI reported `0.180.0` and saved ChatGPT login. Its help-only invocations accepted the generated start and resume flags. These checks made no model call. `python3 -m compileall -q src scripts tests`, `bash -n scripts/sprite_phase2.sh`, and `git diff --check` passed.
- Attempted `bash scripts/sprite_phase2.sh personal personal-agent`. The managed coding sandbox still blocked Fly's socket during organization lookup before any deployment or model turn. The previous Sprite preflight established Codex CLI `0.159.2` with a saved ChatGPT login. Compatibility with that installed CLI and actual conversation continuity remain unverified until the live gate.
- The developer ran the Phase 2 script successfully on the Sprite. Deployment path `/home/sprite/.local/state/personal-agent/personal-agent-phase2-7184d0ae1735`. Codex `0.159.2` used saved ChatGPT authentication and enforced the output schema for all three turns. Manager session `01a2bba2-ef2f-76b3-a1cf-51bdaa3461ab` and worker session `01a2bba3-01ce-70d0-a8cf-e31efb28caf9` were distinct. The third turn resumed the exact manager session and recovered `manager-e1d971d19d71`, while the worker had recorded a different detail. Usage was reported for all three turns. The result was `exact_session_resume: true`. Phase 2 acceptance passed.

### Reproduce Phase 2 from the local project directory

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v && \
  bash scripts/sprite_phase2.sh personal personal-agent
```

Run in a normal terminal with the existing Fly CLI login. The script streams the package into a private directory on the existing Sprite and runs three small read-only turns using saved ChatGPT authentication. It starts a manager conversation, starts a different worker conversation in the same workspace, then resumes the first manager thread by UUID. The output must report `runtime.auth: "chatgpt"`, two distinct session IDs, an identical UUID and unique detail for `manager` and `resumed_manager`, and `exact_session_resume: true`. The printed deployment directory holds the private workspace and `probe-events.jsonl` with observed run and session IDs. If the script fails, record the reported error and resolve it before Phase 3. Phase 3 requires a developer-approved demo issue in the disposable repository and uses the verified `https-gh` Git transport.

## Phase 1 implementation and gate

- `src/personal_agent` is a Python 3.11+ package with typed TOML config, an explicit GitHub repository allowlist, SQLite migrations and transactions, and an injectable runtime readiness probe. The fake runtime launches no model. Accepted delegations and their job IDs are durable, and jobs remain queued in Phase 1.
- The CLI speaks bounded newline-delimited JSON over a Unix socket. A private state directory, socket mode `0600`, and Linux peer UID checks authenticate local control users without network listeners. This is an owner-level boundary. Per-job capabilities and restrictions for managed workers remain later work. An exclusive state-directory lock prevents competing service instances and permits recovery of the socket file after a process crash.
- Submission atomically creates a delegation and its ordered jobs. Repeating an identical submission reuses the existing IDs. Reusing an idempotency key with different content is rejected. The repository allowlist is enforced before the service writes state.
- All 19 automated tests passed in the developer's normal terminal, including the Unix socket service restart, crash recovery, and wire-validation tests. The coding sandbox itself permits 16 tests to run and reports three skips because Unix `bind` returns `EPERM` there. `python3 -m compileall -q src scripts tests`, `bash -n scripts/sprite_phase1.sh`, and `git diff --check` passed. An offline wheel build with `uv build --offline --no-build-isolation --python /usr/bin/python3 --wheel` succeeded. Installation in a fresh temporary virtual environment and `--help` for both console commands passed.
- `scripts/sprite_phase1.sh` is the live gate. It streams the reviewed source to a unique private directory on the existing Sprite, registers a temporary process-only service through Fly, submits a delegation, restarts the service, and verifies a different instance returns the same delegation and job IDs and deduplicates a replay. It unregisters only its named test service and retains the private fixture directory for diagnosis. The test uses no connector request, model, port exposure, or keep-awake lease.
- The developer's first live attempt uploaded `/tmp/personal-agent-phase1-0e9d35a30165.tar.gz` (9,511 bytes) and reached the Sprite deployment bootstrap. It exited before service registration because the remote process received `PermissionError: [Errno 1] Operation not permitted` when unlinking that uploaded archive. The fixed bootstrap reads the tar stream from `fly sprites exec --stdin`, avoiding any remote archive file. Local regression verification ran the same Python extraction code against the Phase 1 archive and checked the extracted application, smoke script, and generated config. Retrying the corrected script from the coding sandbox still failed at Fly organization lookup before reaching the Sprite.
- The developer reran the corrected script. It deployed to `/home/sprite/.local/state/personal-agent/personal-agent-phase1-2314c72fa992`, registered the process-only service, and verified readiness plus the socket owner and mode. Fly reported `Running: yes` and `Ready: true`. The restart changed the service `instance_id` from `675b49f2152a49f1901614e882b5ad89` to `5312f5628f6d473db17e0d96012e34eb`. The delegation `e348908ec6354c5db1896e0fb33cc5d8` and jobs `37cdda980d4c404d89a7447ae885bb4a` and `4f4a3600ee6d44d999fcd880f64b6d30` remained identical and queued. Both responses reported `idempotent_replay: true`. Fly confirmed the temporary service was unregistered. Phase 1 acceptance passed.

### Reproduce Phase 1 from the local project directory

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v && \
  bash scripts/sprite_phase1.sh personal personal-agent YashIIT0909/personal-agent-test
```

Run from a normal terminal that has the existing Fly login. The expected result has `before` and `after` JSON with different `health.instance_id` values, matching delegation and job IDs, and `idempotent_replay: true`. If service cleanup fails, use the service name printed by the script to unregister that test service.

## Phase 0 implementation and local evidence

| Item | Result |
| --- | --- |
| Workspace | The developer initialized this directory and pushed the initial implementation. The latest preflight was deployed from the local workspace by file upload. |
| Preflight | `scripts/sprite_preflight.py` checks versions and saved Codex login, discovers the GitHub and Telnyx connectors, checks GitHub repository identity and Telnyx Call Control application read access, and supports an authorized Git checkout and push dry run. |
| Automated tests | `python3 -m unittest discover -s tests -v` passed all nine tests after the live run. Coverage includes credential suppression, login status, connector URL validation, Git transport selection, private error reporting, dry-run flags, and the separation of Telnyx listing from connector discovery. `python3 -m compileall -q scripts tests` and `git diff --check` passed. |
| Local diagnostic | Python `3.14.10`, Git `2.56.1`, and Codex CLI `0.180.0`. The local `codex login status` confirms ChatGPT sign-in with API-key overrides removed. The status is printed on stderr in this CLI build. The script captures but does not forward that stream. |
| Local connector diagnostic | `sprite-env` is absent on the local machine. Both connector results were `unverified`, exit code `127`, and the preflight exited `1` as expected. The local diagnostic omitted Git network operations because the authorized repository was supplied after that run. |
| Fly CLI | `~/.fly/bin/fly` exists outside `PATH`. Verified flyctl version `0.5.42`. Its default config directory is read-only in this session. A private writable `FLY_CONFIG_DIR` with a symlink to the saved config let flyctl initialize without copying credentials or modifying the original configuration. |
| Sprite deployment | The developer ran the file upload and preflight command twice, first with `--git-transport https` at `/tmp/hackmas-preflight-c15e0d31e6b54060a8312e3f7ff926bd.py`, then with `--git-transport auto` at `/tmp/hackmas-preflight-a219026109294e23a606b735c821ee9b.py`. Both uploads and script executions succeeded. The coding sandbox's own Fly requests failed at organization lookup. |

### First live Sprite run

| Check | Live result |
| --- | --- |
| Runtime | Python `3.14.8`, Git `2.53.0`, and Codex CLI `0.159.2`. |
| Codex sign-in | `unverified`. The initial probe collapsed failed login status into a single label. The updated probe reports the exit code and recognizes an explicit signed-out response. |
| GitHub connector | `connected`. The internal HTTP gateway gave `200` for the private repository and its returned identity matched `YashIIT0909/personal-agent-test`. This verifies live GitHub connector use. |
| Native Git | The HTTPS checkout failed, so the push dry run was never reached. The first probe omitted raw Git diagnostics. The improved probe returns a classified failure without sharing command output. |
| Telnyx | `connected`. The usage example mentioned `/calls`. The separate read-only `GET /v2/call_control_applications` request returned `403`. The cause of that denial and call, playback, recording, and media permissions remain unverified. No call was placed. |

### Follow-up live Sprite run after Codex sign-in

The developer ran the updated preflight through `fly sprites exec` after signing in from the Sprite console. Versions remained Python `3.14.8`, Git `2.53.0`, and Codex CLI `0.159.2`.

| Check | Live result |
| --- | --- |
| Codex sign-in | `chatgpt`, exit code `0` in the non-interactive preflight. A model turn and exact session resume remain Phase 2 checks. |
| GitHub connector | `connected`, HTTP `200`, and `repository_identity_verified: true` again. |
| HTTPS native Git | Clone exited `128` with `credentials_unavailable_or_rejected`. |
| HTTPS with GitHub CLI helper | Clone exited `128` with `credentials_unavailable_or_rejected`. |
| SSH native Git | Clone exited `128` with `ssh_host_verification_failed`. This occurred before GitHub could verify the client's identity. Whether the Sprite already has a usable SSH identity is unknown. |
| Push dry run | Unreached on all paths because every clone failed. |
| Telnyx | `connected`, examples mention `/calls`, and the application-list probe again returned HTTP `403`. Call and media operations remain unverified. |

The developer then ran `ssh -o BatchMode=no -o StrictHostKeyChecking=ask -T git@github.com` inside the Sprite. The displayed Ed25519 fingerprint, `SHA256:+DiY3wvvV6TuJJhbpZisF/zLDA0zPMSvHdkr4UvCOqU`, matched GitHub's published fingerprint. The developer accepted it and SSH added `github.com` to `known_hosts`. GitHub subsequently returned `Permission denied (publickey)`. The successful HTTPS path below resolved the native Git requirement. [GitHub SSH fingerprints](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/githubs-ssh-key-fingerprints)

### Phase 0 acceptance

After signing into GitHub CLI inside the Sprite, the developer ran the preflight with `--git-transport https-gh`. It uploaded successfully to `/tmp/hackmas-preflight-83b4cd0b56894ced9368d5caba8c6128.py`. Python `3.14.8`, Git `2.53.0`, and Codex CLI `0.159.2` ran in the existing Sprite. The non-interactive preflight detected `chatgpt` with status exit `0`. The GitHub connector returned `200` and verified `YashIIT0909/personal-agent-test`. Native Git checkout and push dry run were both `true` with the GitHub CLI HTTPS credential helper. Use this verified transport for Phase 3. Telnyx discovery passed and advertised `/calls`. The separate call-application listing still returned `403`, so the voice phase must verify the connector's allowed paths and live call operations with consent. The preflight made no call or remote branch write. Phase 0 acceptance is complete with that documented voice limitation.

The network error from flyctl was `lookup api.fly.io on 127.0.0.53:53: dial udp 127.0.0.53:53: socket: operation not permitted`. The managed environment restricts network sockets and disables sandbox-approval requests. No alternate authorized Fly connector was available in this session.

## Project publication

The developer confirmed that the push to `main` succeeded from their normal terminal. The workspace now has a Git checkout, and both local `HEAD` and `refs/remotes/origin/main` resolved to `62b2508`. The commit contains the Phase 0 files and the repository's existing `LICENSE`. A direct `git ls-remote` from the coding sandbox still failed to resolve `github.com`. Use the published project for any subsequent deployment that has authorized Git access.

Before the developer's push, `git init --initial-branch=main` in the sandbox failed at `.git/hooks/` because `.git` was mounted read-only. A `main` commit containing the reviewed project files was prepared in an isolated local Git directory. The sandbox's remote-ref lookup, pull, and push attempts failed with `Could not resolve host: github.com`. The separate GitHub plugin was available in the directory but was not connected to this session.

To initialize and publish from the normal terminal with existing GitHub credentials, run the following from the project directory. The first checkout of remote `main` initializes the index while keeping local source files in place. It also restores any files that exist only on the remote branch. When the remote has no `main` yet, the first push creates it.

This in-place procedure passed twice against each of two local fixtures, one with an empty remote and one with existing history, an overlapping `README.md`, and a remote-only file. Both fixtures ended with all six reviewed project files on `main`, and the seeded fixture retained its original commit and remote-only file. The six preflight unit tests also passed on this turn.

```bash
(
  set -e
  hackmas_origin=https://github.com/YashIIT0909/personal-agent-test.git
  git init --initial-branch=main
  if ! git remote get-url origin >/dev/null 2>&1; then
    git remote add origin "$hackmas_origin"
  fi
  [ "$(git remote get-url origin)" = "$hackmas_origin" ]
  [ "$(git symbolic-ref --short HEAD)" = main ]
  git fetch origin
  if git show-ref --verify --quiet refs/remotes/origin/main; then
    if ! git rev-parse --verify --quiet HEAD >/dev/null; then
      git diff --cached --quiet
      git reset --mixed refs/remotes/origin/main
      git ls-files --deleted -z | xargs -0 -r git --literal-pathspecs restore --worktree --
    fi
    git pull --ff-only origin main
  fi
  set -- .gitignore README.md PROGRESS.md \
    hackmas-refined-personal-agent-spec.md scripts/sprite_preflight.py tests/test_sprite_preflight.py
  git add -- "$@"
  if ! git diff --cached --quiet -- "$@"; then
    git commit --only -m 'Add Phase 0 Sprite preflight and tests' -- "$@"
  fi
  git push -u origin main:main
  git ls-remote --exit-code origin refs/heads/main
)
```

## Decisions and scope

- Phase 0 uses a standalone Python 3.11+ script and standard-library tests so diagnostics can run before a virtual environment or app install. Connector requests go only to the documented Sprite-internal HTTP gateway and use no Authorization header. Response bodies stay out of the report.
- The disposable repository is an explicit argument. The script uses native Git authentication separately from the GitHub REST connector. In `auto` mode it tries the existing HTTPS setup, any installed GitHub CLI using a per-command credential helper, then SSH using the existing configuration. It stops after a successful dry run and prints fixed failure labels instead of raw command output. A dry run does not establish branch-policy behavior. Verify an actual separate branch in Phase 3.
- Telnyx discovery reports operation names mentioned in connector examples and probes the call-application listing separately. The Phase 0 preflight requires discovery, while application listing is a diagnostic for the voice phase. The `403` applies to the attempted list request. Inspect the connector's permitted paths before Phase 8, and test call operations only with explicit consent.
- Planned app boundaries are a deterministic Python and SQLite supervisor, private Unix socket control with owner permissions, and independent manager and worker Codex sessions. Select a Unix socket to avoid publishing an administrative TCP listener. Confirm socket placement and service UID when running on the Sprite. These are design decisions for subsequent phases.

## Phase 0 reproducibility

GitHub CLI HTTPS was the verified Git transport. The deploy-key steps remain available as a repository-scoped option. For the Telnyx `403`, inspect the connector's allowed and blocked paths before the voice phase. [Fly.io connector documentation](https://docs.fly.io/sprites/sprites-2/connectors)

### Add a deploy key inside the Sprite

Generate the key under an unused filename. This example leaves the test-repo key without a passphrase so the non-interactive preflight can use it. For a passphrase-protected key, the non-interactive Git process needs access to an unlocked SSH agent.

```bash
mkdir -p -m 700 "$HOME/.ssh"
ssh-keygen -t ed25519 -N '' -f "$HOME/.ssh/personal-agent-test_ed25519" -C personal-agent-test
cat "$HOME/.ssh/personal-agent-test_ed25519.pub"
```

In the GitHub repository, open **Settings → Deploy keys → Add deploy key**. Paste the displayed `.pub` line and select **Allow write access** so the Sprite can push issue branches. The private key stays on the Sprite. Verify that GitHub recognizes the chosen identity:

```bash
ssh -o BatchMode=yes -o StrictHostKeyChecking=yes -o IdentitiesOnly=yes \
  -i "$HOME/.ssh/personal-agent-test_ed25519" -T git@github.com
```

GitHub's authenticated greeting is the success signal for this SSH test, even if the command exits `1`. [GitHub SSH testing guide](https://docs.github.com/en/authentication/connecting-to-github-with-ssh/testing-your-ssh-connection)

### Preflight with the deploy key from the local project directory

```bash
hackmas_fly="$(command -v fly || command -v flyctl || printf '%s\n' "$HOME/.fly/bin/fly")"
hackmas_remote="/tmp/hackmas-preflight-$(python3 -c 'from uuid import uuid4; print(uuid4().hex)').py"
"$hackmas_fly" sprites exec -o personal -s personal-agent \
  --no-port-forward --no-stdin \
  --env 'GIT_SSH_COMMAND=ssh -o BatchMode=yes -o StrictHostKeyChecking=yes -o IdentitiesOnly=yes -i "$HOME/.ssh/personal-agent-test_ed25519"' \
  --file "scripts/sprite_preflight.py:$hackmas_remote" \
  -- python3 "$hackmas_remote" --repo YashIIT0909/personal-agent-test --git-transport ssh
```

### Sign into GitHub CLI inside the Sprite

```bash
gh auth login --hostname github.com --git-protocol https --web
```

Complete the printed device login flow in the local browser using the `YashIIT0909` account. The preflight configures the credential helper per Git command, so it can use the login with the existing global Git settings. Check the active account and repository access inside the Sprite:

```bash
gh api user --jq .login
gh repo view YashIIT0909/personal-agent-test --json nameWithOwner,viewerPermission
```

### Preflight with GitHub CLI from the local project directory

```bash
hackmas_fly="$(command -v fly || command -v flyctl || printf '%s\n' "$HOME/.fly/bin/fly")"
hackmas_remote="/tmp/hackmas-preflight-$(python3 -c 'from uuid import uuid4; print(uuid4().hex)').py"
"$hackmas_fly" sprites exec -o personal -s personal-agent \
  --no-port-forward --no-stdin \
  --file "scripts/sprite_preflight.py:$hackmas_remote" \
  -- python3 "$hackmas_remote" --repo YashIIT0909/personal-agent-test --git-transport https-gh
```

## Remaining phase gates

| Phase | Pending acceptance |
| --- | --- |
| SIP fallback | Server-channel fallback is configured and its receiver passed the no-call preflight. A live fallback call requires separate approval. |
| 10 stretch | Deferred. Retain the adapter and fixture evidence for later live acceptance. |

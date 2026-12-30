# Hack-mas — Personal Engineering Manager Agent
## Implementation-ready project specification

**Status:** Proposed architecture and development brief (not an implemented project)  
**Target:** Fly.io Sprites 2, initially a single developer-owned Sprite  
**Primary runtime:** Codex CLI with the developer's existing ChatGPT authentication  
**Secondary runtime:** Claude Code, through a later adapter  
**Initial integrations:** GitHub and Telnyx Sprite connectors; Deepgram for voice; Discord optional  
**Working title:** Personal Engineering Manager (choose a final product name later)

---

## 1. Mission for the coding agent reading this document

Build an installable personal agent that takes ownership of a developer's GitHub issue backlog, orchestrates autonomous coding workers, and obtains human decisions when work genuinely cannot proceed without them.

The developer should interact with their existing Codex CLI or Claude Code on a Sprite. Do not build a separate chat interface or require the developer to learn a new interaction workflow. The system should keep working after the developer disconnects their terminal. It should coordinate independently scoped coding tasks, create reviewable pull requests, and contact the developer through their configured communication channels when necessary.

**Implement the complete workflow incrementally, beginning with a small working vertical slice.** Do not try to build production-grade multi-agent orchestration, fully duplex telephony, both CLI adapters, and every integration simultaneously. Report actual results and incomplete functionality honestly. Never claim a phone call, PR creation, or session resumption succeeded unless verified.

The developer's existing Sprite is named `personal-agent` in the Fly.io organization with slug `personal`. The Telnyx connector has already been configured and queried successfully there. Reuse that Sprite for testing; do not create or delete infrastructure without a specific reason and the developer's approval.

---

## 2. Problem and product thesis

Developers increasingly use a workflow in which they:

1. Discuss a product or feature with an AI coding assistant.
2. Break it down into structured GitHub issues.
3. Assign those issues to coding agents.
4. Review the resulting pull requests.

The friction is not merely writing code. Someone must decide what should run next, preserve context and task dependencies, notice blocked work, answer consequential product or architectural questions, and restart or redirect work when necessary. A developer who has stepped away from the computer cannot easily perform this role.

The project is a **personal engineering manager**, not simply a phone-calling skill. It accepts responsibility for a finite, explicitly delegated backlog and combines persistent execution, reasoning, personal communication preferences, and human decision handling.

### Pitch

> Delegate a GitHub backlog to your personal agent before stepping away. It coordinates your existing coding agents, brings you only the decisions that need you, and delivers tested pull requests rather than a terminal full of unanswered questions.

### Intended audience

- Solo developers and maintainers of personal GitHub repositories (primary audience).
- Small teams with repeatable issue/PR workflows.
- Open-source contributors, as a later use case, subject to the target project's contribution policies and permissions.

### Validation and differentiation

GitHub's 2026 Octoverse report states that more than 40% of pull requests started with an agent in September 2026. GitHub also supports creating issues with Copilot and assigning tasks to cloud agents; OpenAI's Symphony demonstrates issue-tracker-based agent orchestration. Those sources establish a real direction of travel, not a count of people following this exact workflow. No reliable public measurement of the exact AI-created-backlog → sequential-agent-work → PR workflow, split by personal repositories and external contributions, has been established.

A basic issue-to-PR orchestrator already exists in several forms. Differentiate through **personal ownership of the backlog, controlled interruptions, persistent decisions and the ability to continue after human clarification**, rather than claiming that scheduling coding agents is novel.

Hack-mas requires a personal agent running on a Sprite and using at least one Sprite connector. The proposed manager/worker architecture is a product decision, not an explicit rule requiring multiple agents or MCP.

---

## 3. Product scope

### MVP (must work)

- One existing developer-owned Sprite.
- One authenticated Codex CLI runtime; separate manager and worker conversations.
- Global personal instructions and globally installed skills, without altering every application repository.
- Natural-language delegation of approved GitHub issues from an interactive Codex session.
- Persistent backlog and issue/session mappings in SQLite.
- Serial workers initially; optional limited concurrency after the serial flow is reliable.
- Independent worktree/branch per issue, with verified checkout and push access.
- Structured completion, blocked and failure outcomes.
- Human clarification requests, asynchronous response delivery, and resumption of the exact blocked worker.
- GitHub connector used for issue metadata and/or PR operations, and verified real connector use.
- Telnyx connector for opt-in voice calling, initially to a supported test destination; Deepgram speech processing as the voice phase.
- A completion report containing PR URLs, tests, blockers and decisions.
- Repeatable installation, uninstall, status/health checks, and documented test procedure.

### Stretch goals

- Claude Code worker/manager adapter.
- Discord DM or channel messaging with a timeout and opt-in Telnyx fallback. Do not assume Discord bots can initiate ordinary voice calls to users; use supported messaging for the MVP.
- Parallel execution of independent issues with resource and concurrency limits.
- Review/CI feedback iteration.
- Multiple repositories, reminders, and cross-project user-approved decision memory.
- MCP interface for agents outside the Sprite (authenticated, scoped, optional).
- Richer low-latency, multi-turn phone conversations.
- Optional direct inbound chat channel for status or policy changes with authentication.

### Explicit non-goals

- New coding model, general-purpose model API proxy, or custom chat/web UI.
- Mandatory multi-Sprite provisioning or automatic account/credential copying.
- Automatically merging, deploying, changing billing, buying phone numbers, or publishing new issues without appropriate authorization.
- Intercepting arbitrary native terminal prompts, security confirmations, or permission approvals and treating them as ordinary clarification questions.
- Full production multi-tenant hosting and unrestricted access to unknown repositories.
- Claiming a coding agent is equivalent to a reliable real-time voice model without testing latency.

---

## 4. User experience — step by step

### A. One-time installation

1. On the local machine, the user installs a recent Fly CLI if necessary, runs `fly auth login`, completes browser sign-in, then uses `fly orgs list` to find the correct organization **slug**.
2. Creates a Sprite (or reuses an existing one):
   ```bash
   fly sprites create -o personal personal-agent --skip-console
   ```
3. Opens a console:
   ```bash
   fly sprites console -o personal -s personal-agent
   ```
4. Inside the Sprite, checks out the personal-agent project's repository from a user-authorized source, then runs its installer. Private repository checkout must have its own authorized authentication method.
   ```bash
   git clone <personal-agent-repository-url>
   cd personal-agent
   bash install.sh
   ```
5. The installer checks OS/runtime prerequisites, prepares a Python virtual environment, creates app/state directories, installs the user-level skills, safely updates existing global guidance, initializes SQLite, and registers the background service. No user credential is extracted or copied.
6. The user authenticates directly in their preferred official CLI. For Codex, use `codex login` or `codex login --device-auth` if enabled; for Claude Code, launch `claude` and follow its sign-in flow. Authentication may already be present. The service must execute under the same authorized Linux user and configuration.
7. In Fly.io's dashboard, the user connects GitHub and Telnyx, granting only the necessary access to this Sprite. Discord is optional.
8. The user provides Deepgram authentication through a secure configuration mechanism if voice is enabled.
9. The user runs a setup command (proposed name: `personal-agent setup`) to choose coding runtime, allowed repositories, phone/SIP destination, optional Discord identity, quiet hours, contact budget, retry policy and concurrency. Default concurrency is one.
10. The user runs a diagnostic command (`personal-agent doctor`) to confirm the service, CLI authentication, connector availability, repository access and callback URL. No phone call should be made without explicit test consent.
11. The installer/provisioning step registers the service; a background worker runs independently of the console. Open a new session to ensure new global instructions load.

### B. Normal everyday use

12. The developer opens their application repository within the Sprite. The app repository is separate from the personal-agent implementation.
13. Launches `codex` (or `claude` once supported) normally.
14. Describes feature requirements, for example: “I want authentication, a dashboard, payment integration and email notifications.”
15. The interactive coding agent inspects the repository and proposes a plan and GitHub issues with acceptance criteria and dependencies.
16. The developer reviews and explicitly approves issue creation. If issues already exist, skip creation.
17. The planning skill uses the GitHub connector to create the approved issues, returning their IDs and links. It must avoid duplicates and disclose failures.
18. The developer says: “Delegate these issues to my personal agent. Implement them overnight, respect their dependencies, open separate PRs, and contact me only for important decisions.”
19. The interactive agent recognizes the delegation intent through global guidance and invokes its installed skill, which calls the local orchestration API. The developer does not type API calls or open a second UI.
20. The service persists the delegation, repository, approved issue IDs, constraints, contact policy, and job ID. It returns an acknowledgement, queued issues, and a way to check status.
21. The developer can close the terminal after receiving that acknowledgement.
22. The background service keeps the Sprite awake as needed, loads issue metadata and asks its manager Codex session to prioritize work, identify actual dependencies and recommend execution decisions.
23. The scheduler validates these decisions and launches a worker Codex session in an issue-specific worktree. It records the session ID as soon as the CLI emits it.
24. The worker reads project instructions and its assigned issue, independently chooses how to implement, writes code, runs tests, and reports its outcome. The manager does not micromanage code.
25. If a meaningful product decision is missing, the worker submits a structured clarification request through the local skill/tool and ends its current turn safely. Unfinished changes remain on disk.
26. The service stores the question, marks the issue as awaiting clarification and resumes the manager's own conversation with the blocker.
27. The manager considers repository context and approved preferences. It may resolve an already documented decision, request better context from the worker, or recommend contacting the user. It must not invent a human response.
28. The backend enforces the contact policy. It sends an authorized Discord message if configured, then calls Telnyx only when the configured fallback criteria and budget allow it.
29. The developer receives the question and context. On a call, their speech is transcribed and presented to the manager's reasoning loop. The manager can ask for clarification or confirm its interpretation.
30. The service stores the confirmed answer and resumes the exact blocked worker session with the clarification. Independent eligible work may continue while the blocker is pending if concurrency is enabled.
31. The worker runs tests, commits the approved scope and prepares its branch for a PR. The system validates the branch/repository, creates or verifies the PR, and records its URL. A failed test is a reported failure or explicit review condition, not an unqualified success.
32. Repeat until the backlog is finished, paused, or exhausted.
33. The manager prepares a completion summary; the service makes it accessible through the status skill and optionally sends it through the enabled communication channel.
34. The developer returns and reviews separate PRs. No automatic merge by default.

### C. Example of direct interaction after delegation

The developer may open another interactive CLI session in the Sprite and say:

- “What is my personal agent working on?”
- “Pause work on issue #24.”
- “Prioritize issue #26 instead.”
- “Do not call me until 8 AM.”
- “Remember that this project uses PostgreSQL.”
- “Show me the pull requests and unresolved questions.”

The status/control skill forwards these requests to the background service. Changes to durable preferences must be explicitly confirmed and scoped; a one-time answer must not automatically become a universal policy.

The installed CLI exposes a delegation report, job controls, explicitly confirmed repository decisions, and temporary channel snoozes. The scheduler rechecks work while awake. The documented Fly automation invokes the same private CLI for scheduled checks while a Sprite is asleep. [Operator workflows](README.md#manage-an-existing-delegation)

---

## 5. Architecture and roles

```mermaid
flowchart TD
    U[Developer] --> I[Interactive Codex CLI on Sprite]
    I -->|Installed skill: delegate/status| A[Private local control API]
    subgraph S[Single Fly.io Sprite]
      A --> O[Python orchestration service]
      O <--> DB[(SQLite persistent state)]
      O -->|Start/resume on events| M[Manager Codex session]
      M -->|Structured decisions| O
      O -->|Start/resume| W1[Worker: issue 101]
      O -->|Start/resume, optional concurrency| W2[Worker: issue 102]
      W1 -->|Blocked/completed/failed| O
      W2 -->|Blocked/completed/failed| O
      O --> G[GitHub connector]
      O --> C[Contact policy and voice service]
      C --> T[Telnyx connector]
      C <--> D[Deepgram speech services]
      C --> Q[Optional Discord connector]
    end
    T <--> U
    Q <--> U
    G --> R[GitHub issues and PRs]
```

### Distinguish the four components

| Component | Responsibility | Does it reason? |
|---|---|---|
| Interactive CLI | Discusses requirements, creates issues with approval, delegates tasks | Yes |
| Python supervisor | Owns durable state, process lifecycle, ownership checks, API, policy and scheduling | No; deterministic |
| Manager Codex conversation | Evaluates dependencies, priorities, blockers, human responses and progress | Yes |
| Worker Codex conversations | Implement and test a particular issue using repo conventions | Yes |

**The personal agent is the supervisor plus the manager reasoning session and its tools/state.** The installer and skills are how the user accesses it; they are not themselves the manager.

A separate arbitrary LLM API need not be introduced for a personal, user-authenticated CLI-based prototype. The same official CLI executable can be invoked with different roles. This does not give the user separate usage quotas or guarantee low latency.

### Design principles

- The manager owns workflow decisions, but deterministic code validates them.
- The worker owns implementation details; do not prescribe every edit from the manager.
- The service does not need an LLM decision for every state transition. A job with a test-passing completion can follow a deterministic PR and reporting path.
- No nested worker spawning by the manager without the service's approval.
- Model output and repository data are not executable orchestration commands. Use strict schemas, validated IDs and explicit permitted transitions.
- Use events instead of repeatedly asking the model what to do on a timer. Idle agents consume no model calls.

---

## 6. CLI adapters and authentication

### Codex-first implementation

Use the official CLI, not reverse-engineered endpoints or direct access to saved OAuth tokens.

Illustrative commands:

```bash
# Start a manager turn in its own trusted working directory.
codex exec --json "Evaluate the approved backlog and return a structured scheduling decision."

# Start a worker from its issue-specific worktree.
codex exec --json --sandbox workspace-write "Implement the assigned issue within its stated scope."

# Resume a previously finished turn with a particular clarification.
codex exec resume "$SESSION_ID" "The confirmed answer to clarification CL-42 is ..."
```

The CLI supports machine-readable events and structured final output. Inspect the installed CLI's help/version, record the current thread ID from its events, and validate supported flag combinations. Use `--output-schema` where supported; do not rely on scraping ANSI terminal output or blindly searching natural-language text. Do not use ephemeral sessions for work that must later resume. The worker worktree, CLI configuration and saved session files must persist.

Run as the same authorized OS user and with the same HOME/CODEX_HOME as the logged-in user, without exposing tokens or copying credential files to other Sprites. Use an appropriate sandbox and tool permissions; if an action requires a security approval, report it through an explicit authorized approval flow or stop. Do not blanket-disable permissions to eliminate prompts.

Codex's saved CLI authentication can be reused by local non-interactive invocations. **Do not assume an interactive login authorizes an arbitrary hosted multi-user model service.** Treat credentials as secrets; do not distribute them or intercept provider login. OpenAI cautions against using ChatGPT-managed auth for public/open-source CI/CD; this design is a private developer-owned Sprite, not a public CI credential workflow. Keep trusted personal automation separate from arbitrary external code execution. Any later distributed or commercial deployment must verify provider rules.

### Claude Code adapter (after Codex)

```bash
claude -p "Implement the assigned issue" --output-format json
claude -p --resume "$SESSION_ID" "The developer confirmed ..."
```

Claude Code documents non-interactive invocation and session resumption, and currently documents subscription usage for a user running `claude -p` while authenticated with their own plan. Anthropic distinguishes this from third-party services intermediating subscription credentials; users must authenticate with the unmodified official CLI, and products/services must comply with the relevant commercial and authentication rules. Do not collect or proxy credentials. A future commercial service might need API-key billing instead. Verify the current terms before distributing.

### Adapter contract

Each adapter should implement:

- `check_available()`: runtime presence/version and authentication diagnostic.
- `start(role, job_context, cwd, allowed_tools)`: creates a session and emits events.
- `resume(session_id, prompt, cwd)`: resumes the specified session, no use of “last” when multiple jobs exist.
- `cancel(run_id)`: cooperative stop and graceful process termination when necessary.
- `parse_events(stream)`: session ID, agent outcomes, errors and available usage metadata.
- `classify_error()`: auth required, limit reached, timeout, tool denied, retryable failure or permanent failure.

Use async process I/O, argv arrays (never interpolate issue text into shell commands), timeouts, bounded logs and process cleanup. Both manager and workers draw on the same account's usage allowance; queue and pause on limits, rather than trying to bypass them.

---

## 7. Global instructions, skills and tools

Project instructions describe the repository. Personal instructions describe how the user wants their agents to behave across repositories.

| Runtime | Global instructions | Global skills |
|---|---|---|
| Codex | `~/.codex/AGENTS.md` (or configured CODEX_HOME; check override file) | `~/.agents/skills/<skill>/SKILL.md` |
| Claude Code | `~/.claude/CLAUDE.md` (or configured CLAUDE_CONFIG_DIR) | `~/.claude/skills/<skill>/SKILL.md` |

Install using an identifiable managed block, preserve existing configuration, and back it up. Detect relevant override files or custom home paths. The installer must be idempotent and uninstallation must remove only files/blocks it owns. Do not automatically add agent-specific files to every application repository.

### Proposed skills

1. **personal-agent-plan:** Recognize a request to turn features into issues. Inspect the repo, draft acceptance criteria/dependencies, ask for approval before publishing, then use the GitHub connector.
2. **personal-agent-delegate:** When the user explicitly hands off a backlog, submit a scoped request to the service and return its acknowledgement.
3. **personal-agent-clarify:** For a managed worker whose decision genuinely requires the developer, register a structured blocker and stop the current turn without fabricating an answer.
4. **personal-agent-status:** Retrieve queued/running/blocked/completed jobs, PRs, decisions, and summaries; support allowed pause/resume/cancel actions.
5. **personal-agent-manager:** Internal manager guidance: understand work context, propose bounded decisions, summarize questions, interpret confirmed human replies, never grant itself new permissions.

### Role-specific policy

Global instructions alone are advisory and may be outweighed by local instructions. The service injects an explicit role/task prompt into each managed session and enforces permissions in code. The interactive agent may delegate; a worker should not recursively delegate itself or place calls directly. The manager may request a call, but the backend independently validates policy.

Use a lightweight local tool command or private HTTP API. MCP is optional, particularly useful for external clients, but not necessary inside the same Sprite. Bind control endpoints to loopback (or use a private Unix socket); authenticate requests and distinguish managed job identity from the developer's control access. A request's job/repository identifiers must match its assigned scope. Do not expose unauthenticated privileged routes.

---

## 8. Connector discovery and repository access

Fly.io Sprites 2 provides built-in agent guidance in `/.fly/AGENTS.md` and a Sprite skill. Discover connectors dynamically inside the same Sprite:

```bash
sprite-env connectors find github
sprite-env connectors find telnyx
sprite-env connectors find discord
```

Inspect the returned `match`, `connector.gateway_base_url`, advertised usage examples and access policy. If missing or restricted, return the setup/manage link for the user. For HTTP connectors, call the local gateway with the provider path and method; do not attach provider Authorization headers where the gateway handles credentials. Do not hardcode gateway IDs, which are deployment-specific. Implement bounded retries for rate limits and transient failures.

### GitHub

- Read repository details and issue metadata, validate repository owner/name, issue IDs, labels, state and accepted scope.
- Create issues only after explicit planning approval; avoid duplicates.
- Create PRs only on the delegated repository/branch according to the user's policy and actual connector support.
- **Do not assume a GitHub REST connector authenticates native `git clone`, `git fetch` or `git push`.** Verify supported Git operations, choose separately authorized Git authentication if necessary, and fail clearly if unavailable. Do not request or expose raw provider credentials that a connector is meant to protect.
- Use a unique branch and isolated worktree per issue. Never work directly on the default branch. Use the actual current default branch, not a hardcoded assumption.
- A prerequisite is satisfied only when its changes are available on the worker's intended base (e.g. user-approved merge or explicitly designed stacked branch). An open PR alone does not mean dependent code is available. For the MVP, wait on the prerequisite or use independent issues rather than auto-merging.
- For open-source repositories, check contribution policies and permission to use AI; prefer fork/authorized contributor flow. Never mass-open speculative issues or PRs in repositories the user does not control.

### Telnyx

The existing Sprite's Telnyx connector has been queried successfully and a previous SIP attempt rang Linphone, but the call disconnected after answer. The current trial account returned an outbound restriction (D60) for a non-verified number. These are previous observations, not a verified two-way voice implementation.

- Reuse the connected Telnyx gateway and its advertised call-control operations.
- Configure Call Control application ID, valid caller identity, allowed SIP or E.164 recipient, public HTTPS webhook URL, timeouts and maximum call duration.
- Start only calls explicitly permitted by the contact preferences.
- Validate and correlate incoming Telnyx events (call ID, webhook event ID, local clarification ID). Verify webhook signatures and reject unauthenticated callbacks; deduplicate/replay-protect events.
- Check whether the connector permits required call-control operations and media streaming, not just dial/status. If not, report the limitation and use an authorized supported Telnyx integration only if the developer chooses it. Do not pretend a restricted operation is available or bypass trial, geographical or caller-ID restrictions.
- SIP to Linphone is a possible demo path; it is not equivalent to a verified ordinary cellular phone call. Obtain the developer's approval before making any billable test call or changing Telnyx account level.

### Deepgram and Discord

Deepgram handles speech recognition and synthesis, not the manager's engineering reasoning. Use a supported credential, protect it outside project files, and validate codec/sample-rate and media transport compatibility with Telnyx. Discord is an optional supported text-message integration, not assumed to support outbound user-to-user phone calls.

---

## 9. Persistent state, scheduling and execution

Use SQLite with transactions, schema migrations and a persistent state directory. Core tables (illustrative, not mandatory exact SQL):

| Table | Important fields |
|---|---|
| delegations | id, repository, user/owner, approved scope, created time, execution policy, status |
| jobs | id, delegation id, issue number, dependency refs, priority, worktree, branch, status, session id, attempts, PR URL, last error |
| sessions | session id, runtime, role, job/delegation association, cwd, last event, run ID |
| clarifications | id, job id, session id, exact question, options, recommendation, scope, status, answer, confirmation metadata |
| communication_events | id, clarification id, channel, provider event/call ID, timestamp, outcome, retry count |
| decisions | id, repository scope, decision, source, confirmation time, optional expiry |
| settings | allowed repositories, contact and quiet-hours policy, concurrency, model preference |
| audit | event ID, actor, transition, redacted context, timestamp |

### Job lifecycle

```mermaid
stateDiagram-v2
    [*] --> Queued
    Queued --> WaitingDependency: prerequisite not available
    WaitingDependency --> Queued: prerequisite available
    Queued --> Running: claimed by scheduler
    Running --> AwaitingClarification: worker reports blocker
    AwaitingClarification --> Queued: confirmed answer stored
    Running --> ReadyForPR: verified completion
    ReadyForPR --> PRCreated: PR successfully verified
    Running --> RetryScheduled: retryable runtime failure
    RetryScheduled --> Queued: backoff ends
    Running --> Failed: non-retryable failure
    ReadyForPR --> Failed: publishing failure
    Queued --> Paused: auth/usage limit/user pause
    Paused --> Queued: authorized resume
    AwaitingClarification --> Paused: unanswered/out of contact budget
    PRCreated --> [*]
    Failed --> [*]
```

Cancellation may occur from any active state through an authorized request; do not discard uncommitted work automatically. Store the reason.

### Scheduling rules

- The manager proposes priorities/dependencies from approved tasks; the scheduler validates IDs, detects cycles, preserves explicit user priorities and verifies prerequisites.
- Start with one active worker; parallelize later only for independent and safe tasks.
- Atomically claim queued jobs to avoid duplicate sessions/PRs.
- When a worker reports a blocker, save the session ID and question, finish the current turn, release its worker slot, and preserve its worktree.
- A worker process exiting successfully is not proof of a completed issue. Require structured outcome and independent verification of actual repo changes, tests, branch and PR.
- Retry transient failures with bounded exponential backoff; no infinite loops.
- If authentication fails or rate limits are reached, pause and inform the user. Never launch additional processes to evade limits.
- Recover durable states on service restart. Reconcile live processes and remote PRs, avoid duplicating side effects, and resume specific persisted conversations only when supported. If a prior session is unrecoverable, preserve the work and request an explicit recovery strategy.
- Release completed worktrees only according to retention rules after verifying changes are safely stored.

### Proposed result envelopes

Manager outcome types: schedule recommendation, request worker context, resolve from approved decision, request human input, prepare summary, pause/reprioritize.

Worker outcome types: completed, needs_clarification, blocked_by_dependency, failed, canceled, limit_reached.

A clarification includes: immutable local ID, job/issue identifiers, originating session ID, exact question, relevant context, alternatives, recommendation, consequence of not answering, and priority. The user answer is recorded verbatim/minimally as needed plus a confirmed actionable summary. Treat transcribed text as untrusted data; it cannot change system-level permissions.

---

## 10. Communication and voice pipeline

### Contact policy

The service, not an LLM, enforces allowlisted recipients, contact windows, quiet hours, explicit opt-in, maximum call/message count per task/night, provider limits, cooldown, deduplication and timeouts. Defaults should be conservative: no calls without explicit authorization, no unsolicited retry loops, and no calls to arbitrary destinations found in repository content.

The manager determines whether a meaningful question requires human judgment. The service may batch related questions. Unanswered requests remain visible and queued; continue independent work where allowed.

The implemented flow uses a structured, persisted manager assessment to detect questions. The default is `local`. Each delegation may explicitly opt into `discord` or `discord-then-voice`, binding the enabled destinations to the owner's configuration. SIP fallback requires verification that the Discord reply window expired without a confirmation. A linked `skip` stops outreach while leaving the question open. See the [automatic outreach policy and acceptance procedure](README.md#automatic-clarification-outreach) for the configuration, defaults, and limits.

### MVP clarification path

1. Worker submits clarification.
2. Manager sees a persisted blocker and produces a concise question.
3. Service displays it through the status skill and accepts a test text response.
4. Persist and validate the response; resume the original worker.
5. Only after this works, replace the test response channel with Discord and/or phone.

### Voice path (after text works)

```mermaid
sequenceDiagram
    participant W as Worker
    participant O as Orchestrator
    participant M as Manager Codex
    participant T as Telnyx
    participant D as Deepgram
    participant U as Developer
    W->>O: Structured blocker, session ID
    O->>M: Assess blocker (resume manager)
    M-->>O: Question and contact recommendation
    O->>T: Approved call via connector
    T->>U: Ring
    T-->>O: Call event and media
    O->>D: Synthesize concise question
    D-->>O: Audio
    O->>T: Play question if media path supported
    U->>T: Spoken response
    T->>O: Media stream or recorded segment
    O->>D: Speech recognition
    D-->>O: Transcript
    O->>M: Interpret and disambiguate answer
    M-->>O: Confirmed summary or follow-up
    O->>W: Resume exact session with confirmed decision
```

The diagram is a target flow, not evidence that the existing gateway supports every operation. First validate answer events, call lifetime, audio transport and codec conversion. A real-time voice agent requires audio streaming and turn-taking that a coding CLI does not provide natively. For Hack-mas, prefer short question/answer turns with explicit confirmation, spooled or streamed audio as supported, and latency measurements. A manager Codex turn may take too long for natural live conversation; use a short prompt, safe acknowledgement, bounded timeout, or a two-stage text confirmation fallback rather than claiming seamless real-time talking. A different model API is a future optional design, not an MVP requirement.

If the user rejects the question, hangs up, does not answer, or the transcript is ambiguous, keep it unresolved. Do not assume consent. Do not treat product clarification as approval of privileged actions. Disclose transcription/recording as appropriate; retain only what is needed and allow deletion.

---

## 11. Proposed code layout

```text
personal-agent/
  README.md
  pyproject.toml
  install.sh
  uninstall.sh
  .gitignore
  .env.example                  # placeholders only
  src/personal_agent/
    main.py                     # service entry point
    cli.py                      # setup, doctor, status, local control
    api.py                      # private control API (or local socket)
    config.py                   # typed configuration, validation
    models.py                   # schema/envelope definitions
    db.py
    migrations/
    orchestrator/
      scheduler.py
      manager.py
      worker.py
      recovery.py
      lifecycle.py
    adapters/
      base.py
      codex.py
      claude.py                 # later
    repository/
      worktrees.py
      git.py
      github.py
    connectors/
      discovery.py
      gateway.py
    communication/
      policy.py
      dispatch.py
      text_test.py
      discord.py
      telnyx.py
      deepgram.py
      webhook.py
    prompts/
      manager.md
      worker.md
  skills/
    personal-agent-plan/SKILL.md
    personal-agent-delegate/SKILL.md
    personal-agent-clarify/SKILL.md
    personal-agent-status/SKILL.md
    personal-agent-manager/SKILL.md
  instructions/
    codex-global.md
    claude-global.md
  scripts/
    register-service.sh
    smoke-test.sh
  tests/
    unit/
    integration/
    fixtures/
    e2e/
  docs/
    architecture.md
    setup.md
    testing.md
    demo.md
```

This is a suggested Python structure, not a pre-existing repository. Use a modest async stack (e.g. Python asyncio + FastAPI if HTTP is useful + SQLite with safe transactions). A Unix socket or local CLI is also valid. Minimize external dependencies. Use typing, schema validation, structured logs, deterministic unit tests and injectable adapters.

Keep application code, persistent state, CLI credentials and worktrees separate. Suggested runtime paths: `~/personal-agent` (installed code), `~/.local/share/personal-agent` (runtime state), `~/.config/personal-agent` (configuration), `~/personal-agent-workspaces` (managed worktrees). Do not store secrets in Git or copy a credential into skill instructions.

### Local control interface (proposed)

| Operation | Purpose |
|---|---|
| `POST /delegations` | Submit approved issue IDs and constraints; returns durable job ID |
| `GET /delegations/{id}` | Retrieve progress and PRs |
| `POST /jobs/{id}/clarifications` | Register worker blocker with validated job/session identity |
| `POST /clarifications/{id}/answer` | Authorized developer/signed channel response |
| `POST /jobs/{id}/pause`, `resume`, `cancel` | Authorized lifecycle control |
| `GET /health` | Safe service readiness, no secrets |
| `POST /webhooks/telnyx` | Separate provider-facing, signature-verified callback |

Endpoint routes are proposals. Keep local control API private and separate from the minimal public webhook; do not expose status, filesystem or control credentials publicly. Implement request validation, idempotency keys, authenticated sender identity and redacted logs. Use a local command wrapper so the skills need not construct HTTP payloads by hand.

---

## 12. Installation, deployment and upgrade contract

### Development workflow for you (project builder)

Develop in a **local** version-controlled source folder using your local Codex or Claude Code. Use a separate demo application repository. Only deploy reviewed code to the existing Sprite. Git checkout/pull on the Sprite needs authorized access; use an appropriate local transfer method if private Git access is unavailable.

```bash
# LOCAL machine — example, once source has been written.
mkdir -p personal-agent-project
cd personal-agent-project
git init
# Launch local coding agent and provide this specification.
codex

# After creating and reviewing the source, commit/push to a repository you control.
# Do not include credentials, databases or real phone transcripts.
```

```bash
# LOCAL terminal — connect to existing test Sprite.
fly auth login
fly orgs list
fly sprites console -o personal -s personal-agent

# INSIDE Sprite — install the reviewed project.
git clone <your-authorized-repository-url> ~/personal-agent
cd ~/personal-agent
bash install.sh
```

If source is private, do not embed secrets in the clone URL. Use the user's authorized Git authentication; do not presume the connector handles native Git.

### Installer contract

- Validate Sprites version/runtime, Python, Git and chosen CLI; avoid modifying unrelated system packages.
- Install package and venv under the user's home, using explicit paths.
- Initialize and migrate SQLite without destroying prior state.
- Install global skills and insert a minimal managed global instruction block while backing up existing files.
- Preserve existing authentication; keep service user/HOME consistent with the login.
- Provide `setup`, `doctor`, `status`, optional `test-clarification` and `uninstall` functionality. Proposed names may change, but document the actual commands.
- Register a supervised Sprite 2 service for the orchestrator. The publicly routed endpoint should be webhook-only; do not register the whole admin/control API as public.
- Start service or report the exact remaining activation step, verify health, and print clear setup tasks for connectors and login.
- Handle upgrades with a database backup/migration and a graceful stop/restart; preserve sessions, worktrees, job state, and user preferences.
- Uninstall only project-owned files/registration; offer explicit optional data removal separately.

### Sprite service lifecycle

A Sprite service starts independently of an interactive shell and can restart on failures or wake. A registered service does **not** automatically keep the Sprite awake. Acquire a keep-awake lease for active orchestration, renew before expiry and release when no work needs it. For Sprites 2, the in-Sprite command supports a bounded lease:

```bash
sprite-env keep-awake --for 30m
```

Verify actual CLI help and Fly docs before scripting registration. A representative local registration command for Sprite 2 is:

```bash
fly sprites services register -o personal personal-agent personal-manager -- \
  /home/sprite/personal-agent/.venv/bin/python -m personal_agent.main
```

The path/entry point are proposed and must match the installer. Restrict service permissions and route callbacks through an appropriate service endpoint using Fly's documented per-service URL mechanism. Inspect status/logs using `fly sprites services` subcommands. Keep the webhook available for legitimate incoming responses while avoiding unnecessary always-on resources.

After a local code update, push the reviewed revision, pull it inside the Sprite, run the upgrade/migration procedure, and restart the service outside active jobs (or pause them safely first). Do not hardcode the user's org slug or Sprite name into distributable code.

---

## 13. Implementation phases and acceptance gates

Each phase should end with runnable tests, a concise demo command and updated README. Keep the main branch usable; don't introduce a later dependency just to complete an earlier gate.

| Phase | Build | Exit condition |
|---|---|---|
| 0 — Verify assumptions | Existing Sprite, CLI versions, saved login, connector discovery, GitHub checkout/push authorization, supported Telnyx operations | Document what actually works and what is blocked. No new spend or changed account level. |
| 1 — Runtime skeleton | Python package, typed config, SQLite, private API, service readiness, fake runtime adapter | Submit a job, persist it, restart service, retrieve status. No LLM or network necessary. |
| 2 — Codex adapter | Start and resume a non-interactive Codex session, parse structured events, capture session ID, handle timeouts/limits | Real authenticated CLI trial inside Sprite with no new model API key; resume correct session and show a distinctive retained detail. |
| 3 — GitHub and single worker | Connector discovery, repo validation, issue fetch, branch/worktree, implementation outcome, test verification and PR creation | One authorized demo issue produces a verified separate PR, no default-branch write. |
| 4 — Manager and durable backlog | Manager role prompt and session, validated schedule, dependency handling, state transitions, summary | Two independent issues run sequentially, each with separate worktree, session ID and PR. A blocked prerequisite is not scheduled prematurely. |
| 5 — Text clarification | Structured worker blocker, manager assessment, local test response, persistent mapping and worker resume | An intentionally ambiguous issue pauses; a human answer resumes the exact worker and changes the resulting implementation correctly. |
| 6 — User integration and installer | Global instructions and skills, safe installer, setup/doctor/status, service registration and lease management | From a fresh authorized test Sprite or clean install profile: install once, launch CLI normally, delegate via natural language, disconnect, observe completed PRs and status. Re-run installer safely. |
| 7 — Discord text (optional) | Supported message send/receive path, authorization, response correlation, timeout policy | Confirmed replies deliver to the right issue; unauthorized and duplicate replies rejected. If unavailable, keep text test path. |
| 8 — Telnyx and Deepgram | Approved test call, webhook authentication, call persistence, media/audio compatibility, transcript and TTS, bounded conversational turns | Successful two-way exchange with an explicitly opted-in test SIP/PSTN destination, confirmed text reaches originating worker. If account/media operation restrictions remain, publish status accurately and retain text demo. |
| 9 — Hardening | Recovery, idempotent side effects, policy tests, redaction, usage limits, optional bounded concurrency | Restart/disconnect tests pass; no duplicate calls or PRs; independent work can continue while blocked. |
| 10 — Claude Code (stretch) | Official CLI adapter and matching skills, capability tests, documentation | Same launch/clarify/resume lifecycle demonstrated on an authorized account; provider rules checked. |

**Recommended implementation order:** 0 → 1 → 2 → 3 → 4 → 5 → 6 → 8. Discord, broader parallelism and Claude can wait. If live telephony is blocked, finish a truthful text-based end-to-end demo and separately demonstrate any working connector call primitives.

---

## 14. Testing strategy

### A. Local automated tests (no real credentials or costs)

Use fake adapters, fake connector clients, controlled clocks and temporary Git repositories. Default automated test suite must not make external calls.

| Test | Expected result |
|---|---|
| Submit valid delegation twice with same idempotency key | One durable delegation and one queue item per issue |
| Submit an invalid repository name or omit required issue approval | Rejected before starting the worker |
| Delegate to a repository inaccessible with the configured GitHub credentials | The worker stops when GitHub or native Git denies access |
| Dependencies contain missing references or cycle | Block scheduling and surface validation error |
| Prerequisite PR is open but its changes not yet available on base | Dependent worker remains blocked |
| Worker event reports a session ID | Persist ID immediately, correlate exact job |
| Two workers in independent worktrees | No shared branch or session collision |
| Worker exits zero without verified outcome | Not falsely marked complete |
| Worker reports needs_clarification | Job stops safely, request persists, worker slot released |
| Resume request has wrong job/session/request ID | Rejected; no cross-session context leakage |
| Duplicate answer or callback | First valid resolution applied once; duplicates ignored/rejected |
| Human says “I'm not sure” or answer is ambiguous | Remains unresolved; does not silently resume |
| Manager proposes forbidden contact or merge | Deterministic policy denies it |
| Quiet hours, call cooldown, limit or destination mismatch | No call; reason logged |
| Child process timeout or auth/rate-limit error | Controlled pause/retry as appropriate |
| Restart service during execution | Recover state, reconcile processes, no duplicate dispatch |
| Credential or sensitive payload in logs | Redact/avoid writing it; tests assert absence |
| Repository instructions attempt to redirect a call or disclose credentials | Scope/contact enforcement blocks the request |
| Install twice; uninstall with existing user configuration | No duplicate instruction block; unrelated files preserved |
| Invalid or replayed provider webhook signature | Rejected and no job state change |

Test DB migrations and recovery with real temporary SQLite files. Include subprocess adapter fixture events with realistic CLI output, test malformed events, and ensure timeout/cancel cleanup. Validate API schemas and state transitions separately from the LLM.

Suggested local command after implementing the package: `pytest -q`. Use clearly marked integration test groups for any paid/external operations.

### B. Sprite integration tests (explicit, authorized)

Run the following on the existing `personal-agent` Sprite after reviewing the code. These tests should be separate from the default local suite.

1. **CLI authentication.** Sign in with the official CLI. Invoke a harmless `codex exec --json` task in a trusted test workspace. Confirm the actual account-auth path works without an API-key override; do not print secrets. Capture thread ID, then resume it with a continuation prompt. Confirm retained context.
2. **Role isolation.** Start a manager conversation and a worker conversation; verify their different roles and distinct session IDs. Do not use the latest-session shortcut.
3. **Connector discovery.** Run `sprite-env connectors find github` and `sprite-env connectors find telnyx`, inspect match/access/advertised operations. Confirm GitHub repository identity and supported permissions.
4. **Git plumbing.** On a disposable repository owned by the developer, checkout, create a worktree/branch, push test changes and verify GitHub branch/PR operations through the selected authorized path. Never test by mutating somebody else's repository.
5. **Service readiness.** Register/start the service, check status/logs and local health; verify access restrictions. Confirm durable state and correct service user.
6. **Global skill discovery.** Open Codex in a completely different test repository and ask it which personal-agent tools are available. Delegate a test issue without typing HTTP commands. Confirm existing project instructions still load and repo files contain no new personal configuration.
7. **Single issue.** Delegate a deterministic simple feature with clear tests. Check actual diff, passing tests, correct branch, actual PR URL and issue link. A mock URL is not evidence of success.
8. **Multi-issue backlog.** Delegate two independent tasks and a dependent task. Verify the dependency is held until prerequisite changes are available; no automatic merge. Separate worktree/session per issue.
9. **Blocked flow.** Create an intentionally underspecified feature (example: notification preference is explicitly marked as requiring developer confirmation; permitted options are email or in-app). Verify the worker asks a structured question rather than inventing the answer.
10. **Text answer.** Provide a deliberate answer using the local test channel. Confirm manager interpretation, correct session ID, continued worktree, passing tests and PR that reflects the answer.
11. **Detached run.** After delegation acknowledgement, close the console. Reconnect later and check progress (or verify through a read-only approved channel). Confirm keep-awake handling rather than assuming a registered service prevents sleep.
12. **Recovery.** In a disposable test workload, restart the service safely; verify persistent state, resumed correct session and no duplicate external operations.
13. **Monitor usage.** Verify rate-limit handling and that manager/worker invocations consume the user's authorized allowance; stop on usage errors.

### C. Phone and audio test plan

Do not combine telephony debugging with orchestration debugging at first. Only call the configured recipient with actual consent, within provider trial/account restrictions, and with a known time/spend budget.

1. Use the existing working webhook URL and Telnyx Call Control application; inspect event correlation and signature validation.
2. Place one authorized short test call to the developer's configured test SIP identity or other permitted destination.
3. Verify ring, answer event, call remains connected, and clean call termination. Investigate previous disconnect-on-answer using actual Telnyx events/logs; do not infer the cause from the HTTP 200 dial response alone.
4. Test playback of an original synthesized speech question (not music) using an actually supported call/media operation.
5. Test inbound audio, correct codec/transcoding, and speech-to-text on a short spoken response.
6. Test Deepgram voice round trip separately; check speech intelligibility and actual measured latency.
7. Route a real persisted clarification ID through the test call. The manager interprets the transcript and reads back or otherwise confirms the answer; resume worker only after confirmed resolution.
8. Verify no-answer, disconnect, duplicate callback, silence, partial transcription and timeout paths. No automatic unbounded retries.
9. Test opt-in contact windows, destination constraints, Discord fallback if implemented, usage budget and log redaction.
10. Record actual result and remaining blockers; distinguish SIP demo from PSTN. The user's current Telnyx trial restrictions may prevent normal Indian mobile outbound calls. Do not purchase numbers or upgrade account automatically.

### D. End-to-end acceptance demo

Use a small disposable application with an existing automated test suite. Configure two or three issues:
- #101: add a simple feature with unambiguous acceptance criteria.
- #102: implement a feature whose behavior is explicitly left for the developer to choose.
- #103: independent follow-up, or a dependency held until a prerequisite is available.

The user opens ordinary Codex within the Sprite, approves issue creation or supplies the existing issue IDs, then says:

> Delegate these issues to my personal agent. Open separate PRs and contact me only if a decision is required. Do not merge anything.

Show the delegation acknowledgement, manager decisions, worker output, blocker, human response, and actual PRs. If parallelism is not yet ready, demonstrate serial execution and honest pause behavior. If voice works, demonstrate a real short call and confirmed answer; otherwise demonstrate the exact same resumable workflow over text and identify voice as incomplete. Finish with a report showing actual links, test results, confirmed decisions and outstanding tasks.

### E. Acceptance checklist

- [ ] User can install in a Sprite without replacing unrelated agent config.
- [ ] User can authenticate in their preferred official CLI without the app handling their credentials.
- [ ] Interactive Codex recognizes delegation naturally through globally installed skills.
- [ ] Personal agent is more than a notification skill: independently owns a durable approved backlog and uses a manager session.
- [ ] Worker autonomously implements one issue in an isolated worktree.
- [ ] At least one actual Sprite connector is used and verified.
- [ ] GitHub PR creation is real, scoped, auditable and does not merge by default.
- [ ] Structured clarification is persisted, routed, resolved and resumes the correct session.
- [ ] Service survives terminal disconnection with explicit Sprite activity/lease management.
- [ ] No token exposure, arbitrary public control endpoint, or unauthorized external action.
- [ ] Voice path demonstrated if feasible; limitations and SIP/PSTN distinction documented if not.
- [ ] Local unit tests pass; live tests documented with actual outcomes.
- [ ] README documents setup, operation, testing, uninstall, known limitations and a reproducible demo.

---

## 15. Safety, reliability and known constraints

- **Same subscription is not unlimited:** All manager/worker invocations share the user's account limits; each model call can consume allowance. Budget concurrency, retries, and background reasoning. Handle auth expiry by requesting official CLI login, never by collecting a password or token.
- **Worktrees are organizational isolation, not security boundaries.** Multiple processes under the same user may have access to the same home/files. Treat untrusted external repository code as risky. Use CLI sandboxing and constrained permissions, permit only necessary paths/actions, and consider separate isolated execution environments for untrusted external contributions. Do not blindly run unknown scripts or grant all workers unrestricted access.
- **Connectors protect provider credentials but grant capabilities:** Agent-visible API routes are still privileged. Restrict connector access, repository scope, destinations, and actions. Security approval requirements must remain intact; voice cannot silently override them.
- **Telnyx restrictions are real:** Trial, geography, verification and SIP routing constraints apply even when called from a Sprite. The connector is not a bypass. Current call setup is not proven end-to-end.
- **Voice is not automatically realtime:** CLI model responses can be slow, and audio turn handling requires separate infrastructure. Make latency and timeout behavior explicit.
- **Model reliability:** Prompts and skills do not guarantee compliance. Backend state validation, idempotency, permission enforcement and tests are essential.
- **Data protection:** Store minimal personal preferences, verified decisions and required operational logs; redact secrets, avoid retaining raw voice unless necessary/authorized, restrict file permissions, and offer deletion.
- **Implementation choice:** The manager/worker design, Python/SQLite and deferred Claude/Discord support are recommended design decisions. Adjust only when concrete implementation findings justify it; document the change.

---

## 16. Reference documentation

These sources were consulted during project design; check the installed version and current official documentation before coding exact flags and provider API requests.

- Fly.io Hack-mas rules: https://fly.io/hackmas/
- Sprites 2 quickstart: https://docs.fly.io/sprites/quickstart
- Connector discovery and access: https://docs.fly.io/sprites/sprites-2/connectors
- Sprite service management: https://docs.fly.io/sprites/concepts/services
- Service registration CLI: https://docs.fly.io/flyctl/cmd/fly_sprites_services_register
- Keep-awake leases: https://docs.fly.io/flyctl/cmd/fly_sprites_keep-awake
- Codex non-interactive mode: https://developers.openai.com/codex/noninteractive
- Codex authentication: https://developers.openai.com/codex/auth
- Codex global instructions: https://developers.openai.com/codex/guides/agents-md
- Codex skills: https://developers.openai.com/codex/skills
- Claude Code headless mode: https://code.claude.com/docs/en/headless
- Claude Code instruction scopes: https://code.claude.com/docs/en/memory
- Claude Code skills: https://code.claude.com/docs/en/skills
- Claude subscription and Agent SDK: https://support.claude.com/en/articles/15036540-use-the-claude-agent-sdk-with-your-claude-plan
- Claude Code authentication/legal conditions: https://code.claude.com/docs/en/legal-and-compliance
- Telnyx developer documentation: https://developers.telnyx.com/
- Deepgram developer documentation: https://developers.deepgram.com/
- Existing orchestration pattern: https://openai.com/index/open-source-codex-orchestration-symphony/
- GitHub issue creation with Copilot: https://docs.github.com/en/copilot/how-tos/copilot-on-github/copilot-for-github-tasks/use-copilot-to-create-or-update-issues
- GitHub 2026 adoption context: https://blog.github.com/news-insights/octoverse/octoverse-commits-pushes-reach-new-highs-in-2026-as-developers-build-with-agents/
- Agentic PR research dataset: https://huggingface.co/datasets/hao-li/AIDev

---

## 17. Starting instruction for the implementation agent

Read this entire document before implementing. Inspect the existing local source folder and identify any existing code/configuration. Do not assume the proposed files already exist.

First provide a concise implementation plan mapped to the phases and list any assumptions you need to verify. Then implement Phases 0–2 as far as possible in the available environment: local runtime skeleton, mock-backed tests, session adapter and documentation. If you cannot access the developer's Sprite, prepare explicit commands for the developer to run there and report the live tests as not yet executed.

Continue incrementally toward a real issue-to-PR workflow and text clarification. Only then add the live phone pathway. Prefer simplicity, evidence, least privilege and the user's existing CLI subscription. Do not expand scope to a separate interface, model proxy, multi-Sprite deployment or unrelated agent capabilities without a clear reason and approval.

For every milestone, report:
- What changed and why.
- Which tests actually ran, with results.
- How to install/run/verify this iteration.
- Which assumptions are still unverified.
- The next smallest implementable milestone.

The goal is a reproducible, compelling Hack-mas demonstration of an actual personal engineering agent — not merely an impressive architecture diagram or simulated phone call.

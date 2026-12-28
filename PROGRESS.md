# Implementation handover

## Current phase

**Phase 0, verify assumptions. Local diagnostics and tests are complete. Deployment and live acceptance are blocked. Phase 1 has not started.** The user requires local tests, deployment, and live Sprite acceptance for each phase before proceeding. Consult the user if a dependency blocks verification. The complete specification is `hackmas-refined-personal-agent-spec.md`.

Target the existing Fly.io organization `personal` and Sprite `personal-agent`. The developer authorized `YashIIT0909/personal-agent-test`, an existing private disposable repository, for integration testing. Reuse saved Fly and Codex logins and configured connectors. The preflight made no calls, model invocations, GitHub writes, infrastructure changes, or account changes.

## Phase 0 implementation and local evidence

| Item | Result |
| --- | --- |
| Workspace | The project brief was the only source file at the start. `git status --short` reports that the folder is not a Git repository, and this session exposes `.git` read-only. No commits or remote were created. |
| Preflight | `scripts/sprite_preflight.py` checks versions and saved Codex login, discovers the GitHub and Telnyx connectors, checks GitHub repository identity and Telnyx Call Control application read access, and supports an authorized Git checkout and push dry run. |
| Automated tests | `python3 -m unittest discover -s tests -v` passed all six tests initially and again during the authorized-repository retry. Tests cover credential suppression and login parsing, connector URL validation, the read request path, discovery failures, dry-run Git flags, and the missing-repository gate. `python3 -m compileall -q scripts tests` passed. |
| Local diagnostic | Python `3.14.10`, Git `2.56.1`, and Codex CLI `0.180.0`. The local `codex login status` confirms ChatGPT sign-in with API-key overrides removed. The status is printed on stderr in this CLI build. The script captures but does not forward that stream. |
| Local connector diagnostic | `sprite-env` is absent on the local machine. Both connector results were `unverified`, exit code `127`, and the preflight exited `1` as expected. The local diagnostic omitted Git network operations because the authorized repository was supplied after that run. |
| Fly CLI | `~/.fly/bin/fly` exists outside `PATH`. Verified flyctl version `0.5.42`. Its default config directory is read-only in this session. A private writable `FLY_CONFIG_DIR` with a symlink to the saved config let flyctl initialize without copying credentials or modifying the original configuration. |
| Sprite deployment | Retried `fly sprites exec -o personal -s personal-agent --no-port-forward --no-stdin --file scripts/sprite_preflight.py:/tmp/<unique-file>.py -- python3 /tmp/<unique-file>.py --repo YashIIT0909/personal-agent-test --git-transport https`. It exited `1` before upload during organization lookup, with the same network error as the initial deployment, Sprite list, and Fly authentication checks. HTTPS was the first transport tried. The Sprite's existing Git transport remains unknown. |
| Sprite integration | No remote execution occurred. Sprite existence, saved Codex login, connector discovery and access, Git checkout/push authorization, and Telnyx permitted call operations remain unverified in this session. The Telnyx observations in the brief are historical. |

The network error from flyctl was `lookup api.fly.io on 127.0.0.53:53: dial udp 127.0.0.53:53: socket: operation not permitted`. The managed environment restricts network sockets and disables sandbox-approval requests. No alternate authorized Fly connector was available in this session.

## Publish the project before the live retry

The developer requested that Git be initialized in the current project directory, existing history pulled from `https://github.com/YashIIT0909/personal-agent-test.git`, and the Phase 0 source then pushed to `main` before the next Sprite verification. `git init --initial-branch=main` failed at `.git/hooks/` because the sandbox mounts `.git` read-only. A `main` commit containing the reviewed project files was prepared earlier in an isolated local Git directory. The remote-ref lookup, `git pull --ff-only origin main` from that directory, and the earlier push all failed with `Could not resolve host: github.com`. The remote branch and its history remain unverified. The separate GitHub plugin was available in the directory but was not connected to this session.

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
- The disposable repository is an explicit argument. The script uses native Git authentication separately from the GitHub REST connector and attempts only a dry run against a unique prospective branch. A dry run does not establish branch-policy behavior. Verify an actual separate branch when Phase 3 is authorized.
- Telnyx discovery reports operation names mentioned in connector examples and checks the call-application listing. Examples and successful reads cannot establish authorization to dial, play audio, record, or stream. Verify any documented restrictions in Phase 0 and test call operations only in the opted-in voice gate.
- Planned app boundaries are a deterministic Python and SQLite supervisor, private Unix socket control with owner permissions, and independent manager and worker Codex sessions. Select a Unix socket to avoid publishing an administrative TCP listener. Confirm socket placement and service UID when running on the Sprite. These are design decisions for subsequent phases.

## Resume here

1. Publish the Phase 0 files to the authorized repository's `main` branch and verify the remote commit. Wait for this before retrying live verification.
2. Obtain Fly.io network access in the coding session, or have the developer run the upload and preflight command below from their normal terminal and supply the JSON report. The existing logins stay in their CLIs.
3. Confirm connector access and native Git checkout and push dry-run results for `YashIIT0909/personal-agent-test`. If the Sprite uses SSH for native Git, rerun with `--git-transport ssh` and the Sprite's existing GitHub SSH identity and host trust configuration.
4. Review the Phase 0 results with the developer if any required capability is unavailable. Inspect `sprite-env connectors find github` and `sprite-env connectors find telnyx` in the Sprite for setup, scope, and advertised operations. Record outcomes and the authorized path before closing Phase 0. Leave call-control writes unverified until explicit call consent.
5. Once the Phase 0 gate is resolved, implement Phase 1. Add typed local config, SQLite migrations, authenticated private control, readiness, idempotent delegation/status, and an injected fake runtime. Test locally, deploy to the same Sprite, and exercise a real service restart and persistent status lookup on the Sprite. Record results here before working on Phase 2.

### Live retry from the local project directory

```bash
hackmas_fly="$(command -v fly || command -v flyctl || printf '%s\n' "$HOME/.fly/bin/fly")"
hackmas_remote="/tmp/hackmas-preflight-$(python3 -c 'from uuid import uuid4; print(uuid4().hex)').py"
"$hackmas_fly" sprites exec -o personal -s personal-agent \
  --no-port-forward --no-stdin \
  --file "scripts/sprite_preflight.py:$hackmas_remote" \
  -- python3 "$hackmas_remote" --repo YashIIT0909/personal-agent-test --git-transport https
```

## Remaining phase gates

| Phase | Pending acceptance |
| --- | --- |
| 1 | Durable delegation and status across a service restart in the Sprite. |
| 2 | Start and resume one exact authenticated Codex session in the Sprite and recover a distinctive detail. |
| 3 | Fetch an authorized issue via the GitHub connector and produce a verified separate PR with independently run tests. |
| 4 | Persist manager decisions, run two independent issues serially with separate PRs and sessions, and hold an unavailable prerequisite. |
| 5 | Route a confirmed text answer to the exact worker session and verify the resulting implementation. |
| 6 | Install and reinstall safely in a clean profile, delegate through normal Codex, and finish after terminal disconnect. |
| 7 optional | Verify authorized Discord reply correlation and rejection of duplicate or unauthorized replies if enabled. |
| 8 | Verify the opted-in Telnyx and Deepgram round trip, including media compatibility, transcript confirmation, worker resumption, and provider limits. |
| 9 | Verify restart and disconnect recovery, deduplication, limits, and independent work while a job is blocked. |
| 10 stretch | Demonstrate the official Claude adapter's start, clarification, and exact resume on an authorized account. |

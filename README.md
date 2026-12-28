# Personal Engineering Manager

A personal agent for delegating a GitHub backlog from Codex on a Fly.io Sprite. The current implementation is the Phase 0 Sprite preflight. Deployment and live verification are pending. See [PROGRESS.md](PROGRESS.md) for the current gate and handover.

## Local tests

Run with Python 3.11 or newer. The test suite uses only the Python standard library and makes no external requests.

```bash
python3 -m unittest discover -s tests -v
```

## Check an existing Sprite

Use a terminal with Fly.io network access and your existing Fly CLI login. Set the organization, Sprite, and the slug of an existing, non-empty disposable repository you own and authorize for this test. Run from the local project directory. Set `hackmas_git_transport=ssh` if the Sprite uses its existing SSH configuration for GitHub.

```bash
hackmas_fly="$(command -v fly || command -v flyctl || printf '%s\n' "$HOME/.fly/bin/fly")"
hackmas_org=personal
hackmas_sprite=personal-agent
hackmas_demo_repo=OWNER/REPO
hackmas_git_transport=https
hackmas_remote="/tmp/hackmas-preflight-$(python3 -c 'from uuid import uuid4; print(uuid4().hex)').py"

"$hackmas_fly" sprites exec -o "$hackmas_org" -s "$hackmas_sprite" \
  --no-port-forward --no-stdin \
  --file "scripts/sprite_preflight.py:$hackmas_remote" \
  -- python3 "$hackmas_remote" --repo "$hackmas_demo_repo" \
  --git-transport "$hackmas_git_transport"
```

The JSON report identifies the Python, Git, and Codex versions, Codex's saved login method, and the discovery status of GitHub and Telnyx. It verifies GitHub repository identity through the connector, reads the Telnyx Call Control application list, checks out the authorized repository in a temporary directory, and attempts a Git push dry run. The script removes its temporary checkout. It sends only GET requests through the connector gateway and prints neither gateway URLs nor provider response bodies. The CLI can also show connector access details when diagnosing a failed probe. Inspect those details inside the Sprite before including them in a handover. [Fly.io connector documentation](https://docs.fly.io/sprites/sprites-2/connectors)

A zero exit code means the preflight's read-only checks passed. The actual model turn and continuation, GitHub branch publication and PR, and Telnyx call control and media still require their respective live gates. A push dry run checks the native Git authentication path and leaves branch policy and the actual write for the authorized test in Phase 3. The preflight installs no service, and the uploaded file can be removed after verification.

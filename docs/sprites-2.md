# Operate personal-agent on Sprites 2

Use an operator terminal with the existing Fly login. Set `ORG` and `SPRITE` to the replacement deployment. When the Fly CLI is installed under `~/.fly/bin`, add that directory to `PATH` or set `FLY_CLI` to its absolute path for the project helpers.

## Verify the backend and connectors

From the operator terminal, the metadata commands leave a suspended Sprite asleep.

```bash
fly version
fly orgs list
fly sprites list -o "$ORG" --json
fly sprites api -o "$ORG" "/v1/sprites/$SPRITE" \
  -H 'Sprites-Api-Version: 2026-12-01' | jq -e 'select(.backend == "sprites_2") | {name, organization, backend, status}'
fly sprites info -o "$ORG" "$SPRITE" --json |
  jq '{connectors: [.connectors[] | {provider, allowed}], services: .discovery.sprite.services}'
```

For an approved wake, use the direct Sprite SSH shell. The gateway check displays the discovered URLs in your terminal. Treat them as private.

```bash
ssh "${SPRITE}--default--${ORG}@sprites.dev"
```

```bash
sprite-env --help
sprite-env connectors list | jq '[.connections[] | {name, provider}]'
for provider in github discord telnyx deepgram; do
  sprite-env connectors find "$provider" |
    jq -er 'select(.match == "connected") | .connector.gateway_base_url |
      select(startswith("http://sprite.internal/v1/gateway/"))'
done
personal-agent doctor --connectors
```

Substitute the configured connector name for `discord` when using a Custom API connector. The gateway injects provider credentials. Git checkouts, fetches and pushes still use the profile's native Git transport. [Connectors](https://docs.fly.io/sprites/sprites-2/connectors) · [Troubleshooting](https://docs.fly.io/sprites/sprites-2/troubleshooting) · [Get a Sprite](https://docs.fly.io/sprites/api/2026-12-01/sprites/get-a-sprite)

## Schedule sleeping-Sprite rechecks

In the Sprite shell, get the CLI path and `contact_timezone` from the installed Codex profile. Use the absolute config path in the registered control service's process arguments.

```bash
command -v personal-agent
personal-agent --config "$AGENT_CONFIG" doctor | jq -er .contact_timezone
```

From the project directory in the operator terminal, set `AGENT_BIN`, `AGENT_CONFIG`, and `PROFILE_TZ` to those Sprite values. The default cron runs every 15 minutes. Use `--cron` to choose a different cadence and pass the same value to the doctor check. An exec automation runs as the `sprite` user, so the CLI, config and control socket must belong to that user. [Automations](https://docs.fly.io/sprites/sprites-2/automations)

```bash
recheck=( "$ORG" "$SPRITE" --timezone "$PROFILE_TZ" \
  --agent-bin "$AGENT_BIN" --agent-config "$AGENT_CONFIG" )
bash scripts/sprite_recheck.sh "${recheck[@]}" --paused
fly sprites automations list -o "$ORG" "$SPRITE" --json
# Create the definition paused for review.
bash scripts/sprite_recheck.sh "${recheck[@]}" --paused --apply
fly sprites automations get -o "$ORG" "$SPRITE" personal-agent-recheck
# Enable scheduled compute after reviewing the target and cadence.
fly sprites automations resume -o "$ORG" "$SPRITE" personal-agent-recheck
PYTHONPATH=src python3 -B -m personal_agent.cli doctor automation "${recheck[@]}"
```

The helper previews by default. Provisioning with `--apply` checks the named definition and the ten-automation limit before creating it. It reports drift for operator review. Fly requires the `automations` token action to read it, and also `start`, `stop`, and `exec` to write or run it. The time zone is fixed when the automation is created. Review Fly's delete and recreate workflow if the contact profile changes time zone. [Automations](https://docs.fly.io/sprites/sprites-2/automations) · [Scoped tokens](https://docs.fly.io/sprites/sprites-2/scoped-tokens)

After a scheduled run, use `automations get` to check `last_finished_at`, `last_exit_code`, and `last_error`. An exit code of zero means `wake --wait` reached the private socket. Check delegation status to verify the background eligibility pass or deferred delivery. A review of the platform run and Sprite status after the idle timeout verifies the sleep and wake cycle. [Automations](https://docs.fly.io/sprites/sprites-2/automations) · [Sleep and wake](https://docs.fly.io/sprites/sprites-2/troubleshooting)

The automation uses `--after none` so normal idling governs sleep after the CLI exits. This gives the supervisor time to acquire a bounded lease for work it finds. Leases cover active work and outreach, including an active Discord reply window. Running services and background processes alone leave the idle clock running. The default idle timeout is 30 seconds. Keep automatic idle enabled. [Keep-awake leases](https://docs.fly.io/flyctl/cmd/fly_sprites_keep-awake) · [Sleep and wake](https://docs.fly.io/sprites/sprites-2/troubleshooting)

## Checkpoint before an upgrade or risky job

Wait for active work and outreach to finish. From a direct interactive Sprite SSH shell in the deployed source directory, use the guarded CLI before upgrading. It requires confirmation, takes the worker lock, and stops on a failed checkpoint. The source CLI also works before installing this release.

```bash
PYTHONPATH=src python3 -B -m personal_agent.cli --config "$AGENT_CONFIG" \
  checkpoint create --comment 'Before personal-agent upgrade' --confirm &&
  bash install.sh --register
```

For a risky job, checkpoint before submitting the specific approved issue. Run the following inside the Sprite shell with the approved fixture values.

```bash
personal-agent --config "$AGENT_CONFIG" checkpoint create \
  --comment "Before approved issue $ISSUE" --confirm &&
  personal-agent --config "$AGENT_CONFIG" delegate --repo YashIIT0909/personal-agent-test \
    --issue "$ISSUE" --policy "$POLICY" --idempotency-key "$DELEGATION_KEY"
```

The checkpoint command uses `sprite-env checkpoints create --comment`. Fly documents creation from a guest shell or registered service. HTTP exec returns `409` for guest-side creation. Use the direct SSH shell above for these commands. [Checkpoints and forking](https://docs.fly.io/sprites/concepts/checkpoints)

From the operator terminal, list the platform checkpoint inventory. In the Sprite shell, list mounted checkpoints and compare a specific file as needed. Pass a file safe to display because the diff prints its content changes.

```bash
# Operator terminal
fly sprites checkpoint list -o "$ORG" -s "$SPRITE"

# Inside the Sprite shell
personal-agent checkpoint list
personal-agent checkpoint diff "$CHECKPOINT_ID" "$HOME/.local/bin/personal-agent"
```

Diff reads from `/.sprite/checkpoints/<id>/` only if the snapshot is present and read-only. A changed file makes `diff` return 1. Fly documents the last five mounted snapshots for Sprites 1. The replacement Sprites 2 deployment created `v1` successfully and exposed it through the Fly checkpoint list. The guest had no checkpoint mount, so a mounted diff was unavailable. [Checkpoint mounts in the legacy docs](https://docs.fly.io/sprites/sprites-1/concepts/checkpoints) · [Sprites 2 checkpoint management](https://docs.fly.io/sprites/concepts/checkpoints#manage-checkpoints)

Rollback is a separate manual operation. Stop work and outreach first. From the direct Sprite shell, take a fresh checkpoint using `personal-agent --config "$AGENT_CONFIG" checkpoint create --comment 'Before manual rollback' --confirm`. Once it succeeds and you have inspected the intended rollback ID, leave the shell and run the command below. Restore overwrites the filesystem, replaces services and scheduled automations, restarts the Sprite, and can discard newer receipts and changes to CLI state. Fly prompts for confirmation. [Restore a Sprite](https://docs.fly.io/sprites/concepts/checkpoints#restore-a-sprite) · [Automation restore behavior](https://docs.fly.io/sprites/sprites-2/automations#checkpoints-restores-and-forks)

```bash
fly sprites restore -o "$ORG" -s "$SPRITE" "$ROLLBACK_ID"
```

## Verify public and private service exposure

```bash
fly sprites services list -o "$ORG" "$SPRITE" --json |
  jq '.services | to_entries[] | {name: .key, endpoint: .value.endpoint, exposure: .value.exposure, url: .value.public_url}'
fly sprites config -o "$ORG" "$SPRITE" --json
```

The installed control service has a process and no endpoint. Its socket has mode `0600` and the service verifies the peer UID. Any future status HTTP service should have its own private endpoint. Fly defaults service URLs to organization administrators. To make a specific existing status URL private, use `fly sprites config update -o "$ORG" "$SPRITE" --private-service "$STATUS_SERVICE"`. [Per-service URLs](https://docs.fly.io/sprites/concepts/services)

The replacement Sprite already has the endpoint-only service named `http` on 8080. Its short URL and its per-service URL reach the same receiver. Keep the existing approved callback in `voice-test.toml`. The receiver binds during an approved voice turn, verifies Telnyx callback signatures, and correlates media to the authorized call. The diagnostic route requires a per-run challenge and the prompt uses a per-call URL. Fly routes the service URL to the declared port. [Service registration](https://docs.fly.io/flyctl/cmd/fly_sprites_services_register) · [Per-service URLs](https://docs.fly.io/sprites/concepts/services)

If the receiver endpoint is missing, confirm 8080 is reserved for the voice receiver. With operator approval, use `fly sprites services register -o "$ORG" "$SPRITE" http --port 8080 --protocol http` followed by `fly sprites config update -o "$ORG" "$SPRITE" --url-auth public`. These commands are for the receiver endpoint only. Inspect the URL and service list again afterward. The existing `scripts/sprite_phase8.sh "$ORG" "$SPRITE" --preflight` verifies HTTPS, unsigned callback rejection, and synthetic media without dialing. It wakes the Sprite. [Service registration](https://docs.fly.io/flyctl/cmd/fly_sprites_services_register) · [Per-service URLs](https://docs.fly.io/sprites/concepts/services)

## Set up personal SIP calling

Ask Codex on your Sprite to “Check my existing personal agent SIP configuration, discover what you can, and tell me which values you need from me. Run the receiver check without dialing.” This is an agent guided workflow. The current installer and voice runtime do not populate the voice settings from Telnyx.

1. **Reuse saved settings.** Have the agent inspect the owner-only `voice-test.toml` beside the selected `config.toml` (usually under `~/.config/personal-agent/`, mode `0600`). If it is complete and passes the no-dial check, there is nothing to re-enter. Keep the approved destination and callback when checking an existing setup.
2. **Discover candidates for missing settings.** The agent can check the Telnyx and Deepgram connectors and use read-only Telnyx requests to look for existing applications and caller numbers. Where the connector returns candidates, ask you to confirm which application and caller ID to use. An empty list offers no candidate. A 403 leaves that field unverified. For automatic SIP outreach, the agent should use the same confirmed `sip_destination` in the contact policy and the voice settings.
3. **Supply the remaining values privately.** On `personal/personal-agent`, a fresh setup with no saved values needs the Call Control application ID (`connection_id`), the approved E.164 caller ID (`from_number`), the full Linphone or other SIP address to ring (`sip_destination`), and the Telnyx account's webhook signing public key (`telnyx_public_key`, from Mission Control → Keys & Credentials → Public Key). The requested recipient is a user choice even if Telnyx returns SIP connection or credential records. The provider API keys stay in Fly. [Verified Numbers](https://support-v2.telnyx.com/en/articles/6988813-verified-numbers) · [Webhook signatures](https://support-v2.telnyx.com/en/articles/4334722-how-to-leverage-webhooks)
4. **Verify the callback.** Have the agent reuse the saved `webhook_url` or propose the existing public HTTPS Sprite receiver URL and confirm the path. If there is no usable public receiver URL, follow the [service exposure instructions](#verify-public-and-private-service-exposure). The dial request sends this URL explicitly, so setup can validate the Sprite receiver independently of the Telnyx application's default webhook. Run the no-dial receiver preflight to verify HTTPS routing, unsigned callback rejection, and synthetic WebSocket media. [Telnyx Voice API setup](https://developers.telnyx.com/docs/voice/programmable-voice/voice-api-fundamentals)

### What the Telnyx connector can read

Read-only checks on `personal/personal-agent` on 2026-12-30 verified connector discovery and returned the following results. Each route below uses the `/v2` prefix.

| Setting | GET result on this Sprite | Setup implication |
| --- | --- | --- |
| Caller ID | `/verified_numbers` and lookup of the saved caller returned 403. `/phone_numbers` returned 200 with no records on the requested first page. | Reuse the saved caller or ask for an approved caller ID. The owned number result does not establish whether the account has verified external numbers. |
| Call Control application ID | `/call_control_applications` and retrieval by the saved ID returned 403. | Reuse the saved ID or ask for it from Mission Control. |
| SIP destination | `/connections`, `/credential_connections`, and `/telephony_credentials` returned 403. | Reuse the approved destination or ask which full SIP address to ring. |
| Outbound voice profile | `/outbound_voice_profiles` returned 403. The application lookup could not expose its linked profile. | A profile ID is not a field in the agent's SIP settings. Leave the existing Telnyx routing in place. |
| Webhook configuration | Call Control application reads returned 403. The saved Sprite callback passed the live no-dial receiver check. | Use the validated Sprite callback. Obtain the signing public key from saved settings or the portal. The preflight does not verify live Telnyx signatures or call delivery. |

## Verify automatic Discord outreach

Run this approved gate in the Sprite shell with a fresh issue in `YashIIT0909/personal-agent-test`. The issue must require an explicit answer and the policy must specify the approved paths and independent tests. Ensure `doctor --connectors` reports `discord_transport: "connector"` and `discord_connector_discovered: true`. Run during the configured contact window or with an approved all-day policy.

On the replacement Sprite, the built-in Discord connector returned HTTP 200 for `GET /api/v10/users/@me` and HTTP 403 for `POST /api/v10/users/@me/channels`. Discord returned its own “Unknown Channel” response through the same connector for the channel lookup, post, and history routes tested against a nonexistent channel. For server outreach, set `discord_channel` to the approved text-channel ID and use `--contact discord-channel`. For DMs, configure a [Custom API connector in Fly](https://docs.fly.io/sprites/api/2026-12-01/connectors/create-a-custom-api-connector) with base URL `https://discord.com`, Authorization header auth, and prefix `Bot`. Store the bot token in Fly, grant the Sprite access, and set `connector` in the owner-only `discord.toml`.

```bash
repo=YashIIT0909/personal-agent-test
main_before=$(gh api "repos/$repo/git/ref/heads/main" --jq .object.sha) &&
  personal-agent --config "$AGENT_CONFIG" delegate --repo "$repo" --issue "$ISSUE" \
    --policy "$POLICY" --idempotency-key "$DELEGATION_KEY" --contact discord
personal-agent --config "$AGENT_CONFIG" status "$DELEGATION_ID"
```

Record the waiting job's worker session ID and worktree. Use Discord Reply on the bot's message and enter `confirm 2`. Once the job finishes, run the checks below. Confirm the same worker resumed in the same worktree and its tested PR implements the choice. The head comparison must exit zero. This gate uses the approved Discord recipient and saved Codex account allowance.

```bash
personal-agent --config "$AGENT_CONFIG" report "$DELEGATION_ID"
personal-agent --config "$AGENT_CONFIG" status "$DELEGATION_ID"
main_after=$(gh api "repos/$repo/git/ref/heads/main" --jq .object.sha) &&
  test -n "$main_before" && test "$main_before" = "$main_after"
```

For a delegation that can call after an unanswered server-channel message, use `--contact discord-channel-then-voice`. Approval binds both the channel and the saved SIP destination. The agent waits for confirmed Discord delivery and a verified expired reply window. A linked confirmation or `skip` closes the fallback path. Testing the actual call uses provider quota and needs explicit approval. [SIP fallback workflow](../README.md#verify-an-opted-in-delegation)

## Preview optional egress policy and spend limits

Run the helpers from the operator terminal. Each preview prints the planned command. Egress also prints the exact replacement policy.

```bash
python3 scripts/sprite_limits.py egress "$ORG" "$SPRITE"
python3 scripts/sprite_limits.py spend "$ORG" "$SPRITE" --usd 50
python3 scripts/sprite_limits.py spend "$ORG" "$SPRITE" --show
fly sprites network-policy show -o "$ORG" "$SPRITE" --json
```

| Path | Domains for this profile |
| --- | --- |
| GitHub over HTTPS and GitHub CLI auth | `github.com`, `api.github.com` |
| Saved ChatGPT login and Codex streaming | `auth.openai.com`, `chatgpt.com` (allow WebSocket upgrades) |
| GitHub, Discord, Telnyx, and Deepgram through Fly | `sprite.internal` for the HTTP connector gateway. Fly reaches the upstream APIs. |
| Explicit direct Discord transport | Add `discord.com` with `--discord-direct`. |
| Voice receiver preflight | Add the exact existing callback hostname with `--voice-callback-host "$VOICE_CALLBACK_HOST"`. |

The preview assumes HTTPS Git and the saved ChatGPT login. Test separate browser authentication, repositories with extra dependency hosts, and any SSH transport against the rules before applying. The agent's voice code has one Telnyx and one Deepgram transport, through the connector gateway. [GitHub authentication](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/about-authentication-to-github) · [OpenAI network requirements](https://help.openai.com/en/articles/9247338-network-recommendations-for-chatgpt-errors-on-web-and-apps) · [Fly connector gateway](https://docs.fly.io/sprites/sprites-2/connectors)

**Enabling a network policy disables suspend.** Idle transitions warm-stop the Sprite and end background processes. The first policy cold-restarts it, and a replacement policy can close established outbound connections. Apply only after active jobs and calls finish. Guest-side writes return `403 network_policy_read_only`. Domain rules lack IPv6, end-to-end certificate pinning, and mTLS. For custom trust stores, import the Sprite CA from `/.fly/run/egress/extra-ca.pem` and refresh it after a cold start or host move. Inspect the existing rules before replacing them. [Egress policies](https://docs.fly.io/sprites/sprites-2/egress-policies) · [Troubleshooting](https://docs.fly.io/sprites/sprites-2/troubleshooting)

To authorize a reviewed change, rerun the corresponding preview command with `--apply`. The Fly monthly cap is set in USD and is checked roughly every five minutes against estimated usage before credits. It requires an organization admin or full-access token. Setting it on Sprites 1 returns `403`. This cap covers Fly usage for the Sprite. [Spend limits](https://docs.fly.io/sprites/sprites-2/spend-limits)

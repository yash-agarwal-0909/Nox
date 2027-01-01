#!/usr/bin/env python3
"""Install NOX and configure GitHub, Discord and SIP on your Fly Sprite."""

import argparse
import base64
import http.client
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

# --package replaces this value in the downloadable copy.
RELEASE = ""
FILES = ("install.sh", "uninstall.sh", "setup-nox.py", "instructions", "skills", "src/nox")
FLY_DOCS = "https://fly.io/docs/flyctl/install/"
CONNECTORS = "https://docs.fly.io/sprites/sprites-2/connectors"
CODEX_AUTH = "https://learn.chatgpt.com/docs/auth"
DISCORD_INTERACTIONS = "https://docs.discord.com/developers/interactions/receiving-and-responding"
TELNYX_CALL_CONTROL = "https://developers.telnyx.com/docs/voice/programmable-voice/voice-api-fundamentals"
DISCORD_PORTAL = "https://discord.com/developers/applications"
TELNYX_PORTAL = "https://portal.telnyx.com/"
DEEPGRAM_PORTAL = "https://console.deepgram.com/"
TARGET = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")


class SetupError(Exception):
    pass


def heading(number, title):
    color = sys.stdout.isatty() and "NO_COLOR" not in os.environ
    label = f"  [{number}]  {title}"
    print(f"\n\033[1;36m{label}\033[0m" if color else f"\n{label}", flush=True)


def ask(label, default=None, valid=lambda value: bool(value)):
    while True:
        suffix = f" [{default}]" if default is not None else ""
        value = input(f"    {label}{suffix}: ").strip()
        if not value and default is not None:
            value = default
        if valid(value):
            return value
        print("    Enter a valid value and try again.")


def menu(label, options):
    print(f"    {label}")
    for index, option in enumerate(options, 1):
        print(f"      {index}. {option}")
    choices = {str(index): index - 1 for index in range(1, len(options) + 1)}
    return choices[ask("Select", "1", choices.__contains__)]


def approve(action):
    if ask(action + " [y/n]", "n", lambda value: value.lower() in {"y", "n"}).lower() != "y":
        raise SetupError("Paused at your request. Run the installer again when ready.")


def run(*argv, capture=False, check=True, cwd=None, input_bytes=None):
    result = subprocess.run(
        argv, cwd=cwd, input=input_bytes,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.PIPE if capture else None,
    )
    if check and result.returncode:
        raise SetupError(f"{Path(argv[0]).name} failed with status {result.returncode}.")
    return result


def read_json(*argv):
    try:
        return json.loads(run(*argv, capture=True).stdout)
    except (UnicodeError, ValueError):
        raise SetupError("Expected JSON from Fly. Check that flyctl is up to date.") from None


def bundle(source):
    if not all((source / name).exists() for name in FILES):
        raise SetupError("Use a packaged installer or run this script from the NOX source directory.")
    archive = io.BytesIO()
    def public_source(item):
        path = Path(item.name)
        if item.isdir() and "__pycache__" not in path.parts:
            return item
        if item.isfile() and (
            item.name in FILES
            or (path.parts[0] == "src" and path.suffix == ".py" and "__pycache__" not in path.parts
                and path.stem not in {"demo", "demo_providers", "web"}
                and not path.stem.endswith("_smoke"))
            or (path.parts[0] == "instructions" and path.name == "codex-global.md")
            or (path.parts[0] == "skills" and path.name == "SKILL.md")
        ):
            return item
        return None

    with tarfile.open(fileobj=archive, mode="w:gz") as output:
        for name in FILES:
            output.add(source / name, arcname=name, filter=public_source)
    return archive.getvalue()


def package(destination):
    source = Path(__file__).resolve()
    if RELEASE:
        raise SetupError("Build the downloadable installer from the source checkout.")
    payload = base64.b64encode(bundle(source.parent)).decode("ascii")
    text = source.read_text(encoding="utf-8")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("x", encoding="utf-8") as output:
        output.write(text.replace('RELEASE = ""', f'RELEASE = "{payload}"', 1))
    print(f"Public installer ready: {destination}")


def fly_executable():
    for candidate in (shutil.which("fly"), shutil.which("flyctl"), Path.home() / ".fly/bin/fly"):
        if candidate and os.access(candidate, os.X_OK):
            return str(candidate)
    print(f"    Fly CLI is required. Official instructions: {FLY_DOCS}")
    if not shutil.which("curl") or not shutil.which("sh"):
        raise SetupError("Install Fly CLI using the official instructions and rerun setup.")
    approve("Download and run Fly's official CLI installer on this computer?")
    with tempfile.TemporaryDirectory(prefix="nox-fly-") as folder:
        installer = str(Path(folder) / "install-fly.sh")
        run("curl", "--fail", "--silent", "--show-error", "--location", "--proto", "=https",
            "--proto-redir", "=https", "--output", installer, "https://fly.io/install.sh")
        run("sh", installer)
    for candidate in (shutil.which("fly"), shutil.which("flyctl"), Path.home() / ".fly/bin/fly"):
        if candidate and os.access(candidate, os.X_OK):
            return str(candidate)
    raise SetupError("Fly CLI was not found after installation. Check the installer output.")


def choose_target(fly):
    orgs = read_json(fly, "orgs", "list", "--json")
    slugs = list(orgs) if isinstance(orgs, dict) else [
        item.get("Slug") or item.get("slug") for item in orgs
    ] if isinstance(orgs, list) else []
    slugs = [name for name in slugs if isinstance(name, str) and TARGET.fullmatch(name)]
    if not slugs:
        raise SetupError("No accessible Fly organization. Open https://fly.io/dashboard and check your account.")
    org = slugs[menu("Which organization should own NOX?", slugs)] if len(slugs) > 1 else slugs[0]
    names = run(fly, "sprites", "list", "-o", org, "--quiet", capture=True).stdout.decode().splitlines()
    names = [name for name in names if TARGET.fullmatch(name)]
    choice = menu("Which Sprite should run NOX?", [
        *(f"{name}  ·  reuse this Sprite" for name in names),
        "Create a Sprite  ·  starts a new Fly resource in this organization",
    ])
    if choice < len(names):
        return org, names[choice]
    name = ask("New Sprite name", "nox", lambda value: bool(TARGET.fullmatch(value)) and value not in names)
    approve(f"Create {org}/{name}?")
    run(fly, "sprites", "create", "-o", org, name, "--skip-console")
    return org, name


def configure_receiver_url(fly, org, sprite, *, name, port, path, legacy_port=None):
    def services():
        response = read_json(fly, "sprites", "services", "list", "-o", org, sprite, "--json")
        items = response.get("services") if isinstance(response, dict) else None
        if not isinstance(items, dict):
            raise SetupError("Could not inspect service definitions. Update flyctl before configuring the receiver.")
        return items

    items = services()
    receiver = items.get(name)
    if receiver is None:
        if any((item.get("endpoint") or {}).get("port") == port for item in items.values()):
            raise SetupError(f"Port {port} already belongs to another Sprite endpoint.")
        approve(f"Register and publish the dedicated {name} HTTPS service on port {port}?")
        run(fly, "sprites", "services", "register", "-o", org, "-s", sprite, name,
            "--port", str(port), "--protocol", "http")
    else:
        endpoint = receiver.get("endpoint") or {}
        existing_port = endpoint.get("port")
        if (existing_port != port and (legacy_port is None or existing_port != legacy_port)
                or endpoint.get("protocol") != "http" or receiver.get("process")):
            raise SetupError(f"The {name} service already has a different definition.")
        port = existing_port
        if receiver.get("exposure") != "public":
            approve(f"Make only the {name} endpoint on port {port} public?")
    if receiver is None or receiver.get("exposure") != "public":
        run(fly, "sprites", "config", "update", "-o", org, sprite, "--public-service", name)
    url = services().get(name, {}).get("public_url")
    hostname = urlsplit(url).hostname if isinstance(url, str) else None
    if not hostname or not url.startswith("https://") or not hostname.endswith(".sprites.app"):
        raise SetupError(f"Fly did not return the public HTTPS URL for {name}.")
    return url.rstrip("/") + path, port


def verify_discord_receiver(url):
    import time

    endpoint = urlsplit(url)
    for attempt in range(10):
        connection = http.client.HTTPSConnection(endpoint.netloc, timeout=5)
        try:
            connection.request("POST", endpoint.path, b"{}", {"Content-Type": "application/json"})
            response = connection.getresponse()
            if response.status == 401 and response.getheader("X-NOX-Discord-Callback") == "1":
                return
        except (OSError, http.client.HTTPException):
            pass
        finally:
            connection.close()
        if attempt < 9:
            time.sleep(1)
    raise SetupError("The Discord URL did not reach the NOX signature check. Check the Sprite endpoint and rerun setup.")


def local_setup():
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise SetupError("Run this installer in an interactive terminal.")
    archive = base64.b64decode(RELEASE) if RELEASE else bundle(Path(__file__).resolve().parent)
    print("\n  NOX SETUP\n  Fly Sprite · Codex · GitHub · Discord · SIP")
    heading(1, "Fly account and Sprite")
    fly = fly_executable()
    if run(fly, "auth", "whoami", capture=True, check=False).returncode:
        print("    Approve Fly sign-in in your browser.\n    https://fly.io/dashboard")
        run(fly, "auth", "login")
    org, sprite = choose_target(fly)
    print(f"    Target: {org}/{sprite}")
    outreach = menu("What should this Sprite run?", [
        "Private NOX agent · delegate in Codex and answer there",
        "Private NOX agent with Discord outreach and SIP fallback",
    ]) == 1
    remote = [fly, "sprites", "exec", "-o", org, "-s", sprite, "--no-port-forward"]
    if run(*remote, "--no-stdin", "--", "python3", "--version", capture=True, check=False).returncode:
        run(*remote, "--tty", "--timeout", "10m", "--", "bash", "-c",
            'set -e; command -v apt-get >/dev/null || { echo "Install Python 3.11+ on this Sprite."; exit 1; }; '
            'if [ "$(id -u)" -eq 0 ]; then admin=(); else admin=(sudo); fi; '
            'printf "Install Python on this Sprite with apt? [y/N] "; read -r answer; '
            '[[ "$answer" == y || "$answer" == Y ]]; '
            '"${admin[@]}" apt-get update && "${admin[@]}" apt-get install -y python3')
    # Upload a release to a private staging directory on the selected Sprite.
    staging = run(*remote, "--no-stdin", "--", "mktemp", "-d", "/tmp/nox-setup.XXXXXXXX",
                  capture=True).stdout.decode().strip()
    if not re.fullmatch(r"/tmp/nox-setup\.[A-Za-z0-9]+", staging):
        raise SetupError("Could not create a private directory on the Sprite.")
    try:
        run(*remote, "--stdin", "--", "tar", "-xzf", "-", "-C", staging, input_bytes=archive)
        command = ["--tty", "--timeout", "30m", "--dir", staging, "--", "python3", "-B", "setup-nox.py"]
        # Codex's standard browser login can need a forwarded localhost callback.
        auth = ["--sprite-auth", f"https://fly.io/dashboard/{org}/sprites"]
        if outreach:
            auth.append("--outreach")
        run(*remote[:-1], *command, *auth)

        if outreach:
            configure_outreach(fly, org, sprite, remote, command, staging)
    finally:
        run(*remote, "--no-stdin", "--", "rm", "-rf", "--", staging, check=False, capture=True)
    if menu("Setup verified. What next?", [
        "Open a fresh Codex session  ·  uses its own app server",
        "Return to this terminal",
    ]) == 0:
        run(*remote, "--tty", "--timeout", "12h", "--", "codex", "--no-daemon")


def configure_outreach(fly, org, sprite, remote, command, staging):
    heading(5, "Public HTTPS callbacks")
    saved = run(*remote, "--no-stdin", "--dir", staging, "--", "python3", "-B", "setup-nox.py",
                "--saved-voice-url", check=False, capture=True)
    voice_port = 8080
    if saved.returncode == 0:
        callback = saved.stdout.decode().strip()
    elif saved.returncode == 1:
        choice = menu("How should Telnyx reach the voice receiver?", [
            "Create or reuse NOX's dedicated public HTTPS service",
            "Use an existing public HTTPS callback for the receiver on port 8080",
        ])
        if choice == 0:
            callback, voice_port = configure_receiver_url(
                fly, org, sprite, name="nox-voice", port=8082, legacy_port=8080, path="/telnyx")
        else:
            callback = ask("Public HTTPS callback URL", valid=lambda value: value.startswith("https://"))
    else:
        raise SetupError("Could not inspect existing voice settings on the Sprite.")
    discord_url, _ = configure_receiver_url(fly, org, sprite, name="nox-discord", port=8081,
                                           path="/discord/interactions")
    print(f"    Telnyx Webhook URL: {callback}")
    print(f"    Discord Interactions Endpoint URL: {discord_url}")
    run(*remote, *command, "--sprite-config", "--callback-url", callback, "--voice-port", str(voice_port))
    verify_discord_receiver(discord_url)
    print(f"\n    Telnyx Mission Control → Voice API → your application → Webhook URL (POST):\n    {callback}")
    print(f"    {TELNYX_PORTAL}\n    {TELNYX_CALL_CONTROL}")
    print(f"\n    Discord Developer Portal → your app → General Information → Interactions Endpoint URL:\n    {discord_url}")
    print(f"    {DISCORD_PORTAL}\n    {DISCORD_INTERACTIONS}")
    print("    Save the Discord URL. Discord verifies the signed callback when you save.")
    approve("Have you saved the URLs in the provider portals?")


def connector_status(name, dashboard, providers=None):
    from nox.sprite_connectors import gateway_prefix

    while True:
        result = run("sprite-env", "connectors", "find", name, capture=True, check=False)
        try:
            discovery = json.loads(result.stdout)
            connector = discovery.get("connector") or {}
            if discovery.get("match") == "connected":
                prefix = gateway_prefix(connector["gateway_base_url"], *(providers or (name,)))
                print(f"    Connected: {name}")
                return prefix
        except (KeyError, TypeError, ValueError, AttributeError):
            discovery, connector = {}, {}
        print(f"    In Fly, connect {name}, grant this Sprite access, and save.\n    {dashboard}\n    {CONNECTORS}")
        for item in (connector, discovery, discovery.get("next_step")):
            if isinstance(item, dict):
                for field in ("setup_url", "manage_url", "request_scopes_url", "url"):
                    url = item.get(field)
                    if isinstance(url, str) and urlsplit(url).scheme == "https" and urlsplit(url).hostname == "fly.io":
                        print(f"    {url}")
        input("    Press Enter after saving in Fly, or Ctrl+C to pause. ")


def telnyx_choices(prefix, route, field, pattern, name_field=None):
    connection = http.client.HTTPConnection("sprite.internal", timeout=10)
    try:
        connection.request("GET", f"{prefix}/v2/{route}?page%5Bsize%5D=20")
        response = connection.getresponse()
        if response.status != 200:
            print(f"    Telnyx {route} returned HTTP {response.status}. Use a value from Mission Control.")
            return []
        data = json.loads(response.read(262144))["data"]
        return [(row[field], row.get(name_field)) for row in data
                if isinstance(row, dict) and isinstance(row.get(field), str) and pattern.fullmatch(row[field])]
    except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError):
        print(f"    Could not read Telnyx {route}. Use a value from Mission Control.")
        return []
    finally:
        connection.close()


def select_value(label, candidates, pattern):
    if candidates:
        labels = []
        for value, description in candidates:
            safe = re.sub(r"[^\w .-]", "", description)[:60] if isinstance(description, str) else ""
            labels.append(f"{value}  ·  {safe}" if safe else value)
        choice = menu(label, [*labels, "Enter another value from Mission Control"])
        if choice < len(candidates):
            return candidates[choice][0]
    return ask(label, valid=pattern.fullmatch)


def verify_installation(command, repository=None):
    import time

    for _ in range(20):
        result = run(command, "doctor", "--connectors", capture=True, check=False)
        if result.returncode == 0:
            break
        time.sleep(1)
    else:
        raise SetupError("The NOX service did not become ready. Run ~/.local/bin/nox doctor --connectors on the Sprite.")
    if repository:
        run(command, "doctor", "--connectors", "--repo", repository)


def sprite_auth(dashboard, outreach):
    os.environ["PYTHONPATH"] = str(Path.cwd() / "src")
    sys.path.insert(0, str(Path.cwd() / "src"))
    heading(2, "Codex and GitHub sign-in")
    if sys.version_info < (3, 11):
        raise SetupError("Install Python 3.11 or later on this Sprite.")
    tools = ("git", "gh", "openssl") if outreach else ("git", "gh")
    packages = [name for name in tools if not shutil.which(name)]
    if not shutil.which("codex") and not shutil.which("npm"):
        packages.append("npm")
    if run(sys.executable, "-c", "import ensurepip", capture=True, check=False).returncode:
        packages.append("python3-venv")
    if packages and shutil.which("apt-get"):
        admin = [] if os.geteuid() == 0 else ["sudo"]
        approve(f"Install missing Sprite packages ({', '.join(packages)}) with apt?")
        run(*admin, "apt-get", "update")
        run(*admin, "apt-get", "install", "-y", *packages)
    for name, link in (("git", "https://git-scm.com/downloads"), ("gh", "https://cli.github.com/"),
                       ("codex", "https://learn.chatgpt.com/docs/cli")):
        if not shutil.which(name):
            if name == "codex" and shutil.which("npm"):
                approve("Install the official Codex CLI with npm on this Sprite?")
                run("npm", "install", "-g", "@openai/codex")
            if not shutil.which(name):
                raise SetupError(f"Install {name} on the selected Sprite using {link}, then rerun setup.")
    from nox.adapters.codex import CodexRuntime
    from nox.config import valid_repository
    from nox.github import GitHub
    from nox.installer import Layout, legacy_layout
    from nox.models import ControlError

    if not CodexRuntime().check_available().available:
        print(f"    Sign in with your ChatGPT account. Device login may need to be enabled.\n    {CODEX_AUTH}")
        mode = menu("Choose a Codex login method", [
            "Device code  ·  authorize in your local browser",
            "Standard login  ·  open or forward the browser callback",
        ])
        command = ["codex", "login", "--device-auth"] if mode == 0 else ["codex", "login"]
        run(*command)
        if not CodexRuntime().check_available().available:
            raise SetupError("The installed Codex CLI still does not report a saved ChatGPT login.")
    if run("gh", "auth", "status", "--hostname", "github.com", capture=True, check=False).returncode:
        print("    Authorize GitHub CLI for Git in your browser.\n    https://github.com/login/device")
        run("gh", "auth", "login", "--hostname", "github.com", "--git-protocol", "https", "--web")
    run("gh", "auth", "setup-git", "--hostname", "github.com")
    connector_status("github", dashboard)
    repository = ask("GitHub repository to verify (OWNER/REPO)", valid=valid_repository)
    try:
        github = GitHub.discover()
        github.repository(repository)
        route = f"/repos/{repository}"
        github.request("GET", f"{route}/issues?per_page=1")
        github.request("GET", f"{route}/pulls?per_page=1")
    except ControlError as exc:
        raise SetupError(f"The Fly GitHub connector could not read {repository} ({exc}). Check the repository grant.") from None
    push = run("gh", "api", "--hostname", "github.com", route, "--jq", ".permissions.push",
               capture=True, check=False)
    if push.returncode or push.stdout.strip() != b"true":
        raise SetupError(f"The GitHub CLI account needs permission to push branches to {repository}.")
    layout = Layout.current()
    install_args = ["--register"]
    if legacy_layout(layout).manifest.is_file():
        approve("Upgrade the previous installation to NOX, keeping its settings, jobs, and worktrees?")
        install_args.append("--migrate")
    run("bash", "install.sh", *install_args)
    verify_installation(str(layout.binary("nox")), repository)
    print("    Private NOX is ready. Give Codex a GitHub issue link and approve the work scope.")
    if not outreach:
        return

    heading(3, "Discord bot and Fly connector")
    print(f"    Create or reuse your Discord bot. Use its Installation link to invite it.\n    {DISCORD_PORTAL}")
    print("    For server outreach, grant View Channel, Send Messages, and Read Message History.")
    print("    Store the bot token in Fly. For a custom connector use https://discord.com")
    print("    with Authorization header auth and the Bot prefix. Use a custom connector for")
    print("    DMs if the built-in connector blocks opening them.")
    print("    https://docs.fly.io/sprites/api/2026-12-01/connectors/create-a-custom-api-connector")

    heading(4, "Telnyx and Deepgram")
    print(f"    Telnyx: reuse a Voice API application and approved caller ID.\n    {TELNYX_PORTAL}")
    print("    Store the Telnyx API key in Fly. Keep the webhook signing public key for step 6.")
    print("    https://developers.telnyx.com/docs/voice/programmable-voice/voice-api-fundamentals")
    print("    https://support-v2.telnyx.com/en/articles/4334722-how-to-leverage-webhooks")
    print(f"    Deepgram: create or select a project API key in the console and store it in Fly.\n    {DEEPGRAM_PORTAL}")
    print("    https://developers.deepgram.com/docs/create-additional-api-keys")
    connector_status("telnyx", dashboard)
    connector_status("deepgram", dashboard)


def sprite_config(callback, voice_port):
    sys.path.insert(0, str(Path.cwd() / "src"))
    from nox.config import Config
    from nox.contact_policy import ContactPolicy, SIP_ADDRESS, SNOWFLAKE
    from nox.discord_clarification import Discord
    from nox.installer import Layout, existing_manifest, sprite_service, write_file
    from nox.models import ControlError
    from nox.sprite_connectors import DISCORD_PROVIDERS
    from nox.worker import worker_lock
    import tomllib

    heading(6, "Discord destination, contact policy and SIP settings")
    layout = Layout.current()
    config = Config.load(layout.config)
    voice_file = layout.config.with_name("voice.toml")
    discord_file = layout.config.with_name("discord.toml")
    python = str(layout.data / ".venv/bin/python")
    if run(python, "-c", "import aiohttp", capture=True, check=False).returncode:
        run(python, "-m", "ensurepip")
        run(python, "-m", "pip", "install", "aiohttp>=3.13.3,<4")
    if not shutil.which("openssl"):
        raise SetupError("Install OpenSSL on the Sprite for signed webhook verification.")
    original_config = layout.config.read_bytes()
    contact = tomllib.loads(original_config.decode()).get("contact")
    original_discord = None
    discord_fields = {}
    voice_bytes = None

    def toml_fields(fields):
        return "".join(f"{key} = {json.dumps(value, ensure_ascii=False)}\n" for key, value in fields.items()).encode()

    if contact is None:
        print("    Copy your Discord user ID with Developer Mode enabled.")
        print("    https://support.discord.com/hc/en-us/articles/206346498")
        existing_discord = Discord.load(discord_file) if discord_file.exists() else None
        user = (existing_discord.recipient if existing_discord else
                ask("Approved Discord user ID", valid=lambda value: bool(SNOWFLAKE.fullmatch(value))))
        contact = {"discord_recipient": user}
    else:
        user = contact["discord_recipient"]

    if discord_file.exists():
        discord = Discord.load(discord_file, default_recipient=user)
        original_discord = discord_file.read_bytes()
        if discord.recipient != user:
            raise SetupError("The existing Discord user and contact policy differ. Review them before continuing.")
        if discord.token is None:
            connector_status(discord.connector, "https://fly.io/dashboard", DISCORD_PROVIDERS)
    else:
        transport = menu("Which Discord connector will NOX use?", [
            "Built-in Discord  ·  use for an approved server channel",
            "Custom API connector  ·  use for a custom bot or DM access",
        ])
        connector = ("discord" if transport == 0 else ask("Fly connector name", valid=lambda value: bool(
            re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_. -]{0,63}", value))))
        connector_status(connector, "https://fly.io/dashboard", DISCORD_PROVIDERS)
        api_path = "/api/v10"
        if transport:
            base = menu("What base URL did you save in Fly?", [
                "https://discord.com  ·  NOX adds /api/v10",
                "https://discord.com/api/v10  ·  the connector already includes the API prefix",
            ])
            api_path = "" if base else "/api/v10"
            discord_fields.update(connector=connector, api_path=api_path)
        discord_fields["recipient_id"] = user
        discord = Discord(user, connector=connector, api_path=api_path)

    try:
        bot = discord.call("GET", "/users/@me")
    except ControlError:
        raise SetupError("Discord bot identity could not be verified through the selected transport.") from None

    if not discord.application_public_key:
        print(f"    Copy the Public Key from General Information for the Discord application behind this bot.\n    {DISCORD_PORTAL}")
        if isinstance(bot, dict) and isinstance(bot.get("id"), str) and SNOWFLAKE.fullmatch(bot["id"]):
            print(f"    https://discord.com/developers/applications/{bot['id']}/information")
        discord_fields["application_public_key"] = ask(
            "Discord application public key", valid=re.compile(r"[0-9a-fA-F]{64}").fullmatch)
    discord_bytes = None
    if discord_fields:
        discord_bytes = ((original_discord.rstrip() + b"\n") if original_discord else b"") + toml_fields(discord_fields)

    existing_contact = config.contact is not None
    if existing_contact and config.contact.discord_channel:
        try:
            discord.verify_text_channel(config.contact.discord_channel)
        except ControlError:
            raise SetupError("The bot could not read the saved Discord channel. Check its permissions and connector policy.") from None
    if not existing_contact:
        mode = menu("Where should NOX ask questions before SIP fallback?", [
            "Discord server channel  ·  replies must come from your approved Discord user",
            "Discord DM  ·  the connector must allow the bot to open a direct message",
        ])
        if mode == 0:
            channel = ask("Discord channel ID or channel link", valid=lambda value: bool(
                SNOWFLAKE.fullmatch(value) or re.fullmatch(r"https://discord\.com/channels/\d+/\d{16,20}", value)
            )).rsplit("/", 1)[-1]
            try:
                discord.verify_text_channel(channel)
            except ControlError:
                raise SetupError("The bot could not read the selected channel. Check its permissions and Fly connector policy.") from None
            contact["discord_channel"] = channel
        else:
            approve("Verify the approved DM destination by opening an empty Discord conversation?")
            try:
                discord.open_dm()
            except ControlError:
                raise SetupError("Discord could not open a DM. Grant the custom connector access to "
                                 "POST /api/v10/users/@me/channels or use a server channel.") from None
        from zoneinfo import available_timezones
        contact["timezone"] = ask("Contact time zone (for example Asia/Kolkata)", "UTC",
                                  available_timezones().__contains__)
        fmt = re.compile(r"(?:[01]\d|2[0-3]):[0-5]\d").fullmatch
        contact["window_start"] = ask("Earliest contact time (24-hour)", "09:00", fmt)
        contact["window_end"] = ask("Latest contact time (24-hour)", "20:00",
                                    lambda value: bool(fmt(value)) and value != contact["window_start"])
        print("    Defaults: 3 Discord messages/day, 1 call/day, 15-minute cooldown and reply window.")

    with tempfile.TemporaryDirectory(prefix="nox-voice-") as temp:
        staging = Path(temp)
        if voice_file.exists():
            selected_voice = voice_file
            if voice_file.is_symlink():
                raise SetupError("The voice configuration must be an owner-only regular file.")
            settings = tomllib.loads(voice_file.read_text())
            destination = settings.get("sip_destination", "")
            if destination and ":" not in destination:
                destination = "sip:" + destination
        else:
            print("    Open the Call Control application in Mission Control for its ID and approved caller ID.")
            print(f"    {TELNYX_PORTAL}\n    https://support.telnyx.com/en/articles/6988813-verified-numbers")
            print("    Copy the signing public key from Keys & Credentials → Public Key.")
            print("    Use the full address for a registered SIP client such as Linphone. https://www.linphone.org/")
            destination = contact.get("sip_destination") or ask("SIP address to ring", valid=SIP_ADDRESS.fullmatch)
            prefix = connector_status("telnyx", "https://fly.io/dashboard")
            app_id = re.compile(r"[0-9]{1,24}")
            caller = re.compile(r"\+[1-9][0-9]{6,14}")
            apps = telnyx_choices(prefix, "call_control_applications", "id", app_id, "application_name")
            numbers = dict.fromkeys([
                *telnyx_choices(prefix, "verified_numbers", "phone_number", caller),
                *telnyx_choices(prefix, "phone_numbers", "phone_number", caller),
            ])
            if callback is None:
                raise SetupError("The saved voice configuration disappeared. Rerun setup to select its callback.")
            settings = {
                "connection_id": select_value("Call Control application ID", apps, app_id),
                "from_number": select_value("Approved E.164 caller ID", list(numbers), caller),
                "sip_destination": destination,
                "webhook_url": callback,
                "receiver_port": voice_port,
                "telnyx_public_key": ask("Telnyx signing public key",
                                        valid=lambda value: bool(re.fullmatch(r"[A-Za-z0-9+/]{43}=", value))),
            }
            voice_bytes = toml_fields(settings)
            selected_voice = staging / "voice.toml"
            write_file(selected_voice, voice_bytes)
        if contact.get("sip_destination") and contact["sip_destination"] != destination:
            raise SetupError("The saved contact policy and voice destination differ. Review them before continuing.")
        profile = original_config
        if existing_contact and not contact.get("sip_destination"):
            profile, replacements = re.subn(
                rb"(?m)^([ \t]*\[contact\][ \t]*(?:#[^\r\n]*)?\r?\n)",
                lambda match: match[0] + toml_fields({"sip_destination": destination}),
                original_config, count=1,
            )
            if not replacements:
                raise SetupError("Add the approved sip_destination to the existing contact policy and rerun setup.")
        contact["sip_destination"] = destination
        ContactPolicy.parse(contact)
        if not existing_contact:
            profile = original_config.rstrip() + b"\n\n[contact]\n" + toml_fields(contact)
        if tomllib.loads(profile.decode()).get("contact") != contact:
            raise SetupError("The generated contact policy differs from the approved settings.")
        approve("Verify these settings and save the private configuration on this Sprite?")

        heading(7, "Verify and open NOX")
        env_command = ("env", f"PYTHONPATH={Path.cwd() / 'src'}", python, "-B")
        try:
            with worker_lock(config):
                if layout.config.read_bytes() != original_config:
                    raise SetupError("The agent profile changed during setup. Rerun the wizard to use the latest settings.")
                run(*env_command, "-m", "nox.voice_receiver", "--config", str(selected_voice),
                    "--state", str(staging / "state"), "--verify-speech")
                if voice_bytes is not None:
                    write_file(voice_file, voice_bytes)
                if discord_bytes is not None:
                    if (discord_file.read_bytes() if discord_file.exists() else None) != original_discord:
                        raise SetupError("Discord settings changed during setup. Rerun the wizard.")
                    write_file(discord_file, discord_bytes)
                if profile != original_config:
                    write_file(layout.config, profile)
        except ControlError as exc:
            raise SetupError(f"Could not finish setup ({exc.code}). Wait for active NOX work to finish and retry.") from None
        service = existing_manifest(layout)["service"]
        sprite_service("restart", service)
        verify_installation(str(layout.binary("nox")))
        print("    NOX saved the outreach settings. Finish the provider portal steps to enable callbacks.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--package", type=Path, metavar="FILE", help="Build a self-contained public installer from this checkout")
    actions.add_argument("--sprite-auth", help=argparse.SUPPRESS)
    actions.add_argument("--sprite-config", action="store_true", help=argparse.SUPPRESS)
    actions.add_argument("--saved-voice-url", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--callback-url", help=argparse.SUPPRESS)
    parser.add_argument("--voice-port", type=int, default=8080, help=argparse.SUPPRESS)
    parser.add_argument("--outreach", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.callback_url is not None and not args.sprite_config:
        parser.error("--callback-url requires --sprite-config")
    try:
        if args.package:
            package(args.package)
        elif args.sprite_auth:
            sprite_auth(args.sprite_auth, args.outreach)
        elif args.sprite_config:
            sprite_config(args.callback_url, args.voice_port)
        elif args.saved_voice_url:
            import tomllib
            sys.path.insert(0, str(Path.cwd() / "src"))
            from nox.config import default_config_path
            path = default_config_path().with_name("voice.toml")
            if not path.exists():
                return 1
            print(tomllib.loads(path.read_text())["webhook_url"])
        else:
            local_setup()
    except (EOFError, KeyboardInterrupt):
        print("\n  Setup paused. Run it again to continue.", file=sys.stderr)
        return 1
    except SetupError as exc:
        print(f"\n  Setup: {exc}", file=sys.stderr)
        return 1
    except (OSError, ValueError, KeyError):
        print("\n  Setup could not read or apply the configuration. Check the saved settings and retry.", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

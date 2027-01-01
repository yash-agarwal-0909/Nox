import { useEffect, useState, type MouseEvent, type ReactNode } from "react";
import { Check, Copy } from "lucide-react";
import styles from "./setup-guide.module.css";

const project = "https://github.com/yash-agarwal-0909/Nox";
const flyDashboard = "https://fly.io/dashboard";
const flyConnectors = "https://docs.fly.io/sprites/sprites-2/connectors";
const telnyxPortal = "https://portal.telnyx.com/";
const installerPath = "/downloads/setup-nox.py";

const sections = [
  ["start", "Before you start"],
  ["sprite", "1. Fly and Sprite"],
  ["accounts", "2. Codex and GitHub"],
  ["discord", "3. Discord bot"],
  ["providers", "4. Telnyx and Deepgram"],
  ["receiver", "5. HTTPS callbacks"],
  ["settings", "6. Contact and SIP settings"],
  ["verify", "7. Verify and open NOX"],
  ["first-task", "Your first task"],
  ["troubleshoot", "Troubleshooting"],
] as const;

function jumpToSection(event: MouseEvent<HTMLAnchorElement>) {
  if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;

  const section = document.getElementById(event.currentTarget.hash.slice(1));
  const heading = section?.querySelector("h3");
  const scroller = section?.parentElement;
  if (!section || !heading || !scroller) return;

  event.preventDefault();
  scroller.scrollTop = section.offsetTop - 4;
  heading.focus({ preventScroll: true });
}

function Note({ title, children }: { title: string; children: ReactNode }) {
  return (
    <aside className={styles.note}>
      <h4>{title}</h4>
      <p>{children}</p>
    </aside>
  );
}

function Command({ label, children }: { label: string; children: string }) {
  const [status, setStatus] = useState<"idle" | "copied" | "failed">("idle");

  useEffect(() => {
    if (status === "idle") return;
    const reset = window.setTimeout(() => setStatus("idle"), 2500);
    return () => window.clearTimeout(reset);
  }, [status]);

  async function copyCommand() {
    try {
      await navigator.clipboard.writeText(children);
      setStatus("copied");
    } catch {
      setStatus("failed");
    }
  }

  return (
    <figure>
      <figcaption className={styles.commandCaption}>
        <span>{label}</span>
        <button type="button" className={styles.copyButton} onClick={copyCommand}>
          {status === "copied" ? <Check size={14} aria-hidden="true" /> : <Copy size={14} aria-hidden="true" />}
          {status === "copied" ? "Copied" : status === "failed" ? "Copy failed" : "Copy"}
        </button>
        <span role="status" className="sr-only">
          {status === "copied" ? "Command copied to clipboard." : status === "failed" ? "Could not copy the command." : ""}
        </span>
      </figcaption>
      <pre><code>{children}</code></pre>
    </figure>
  );
}

export default function SetupGuide() {
  const [installerUrl, setInstallerUrl] = useState(process.env.NEXT_PUBLIC_NOX_INSTALLER_URL);
  useEffect(() => {
    if (!process.env.NEXT_PUBLIC_NOX_INSTALLER_URL) {
      setInstallerUrl(new URL(installerPath, window.location.origin).href);
    }
  }, []);

  return (
    <div className={styles.workspace}>
      <header className={styles.header} data-demo-anim="down">
        <h2>Set up NOX on your Sprite</h2>
        <p>Run one terminal wizard, connect your accounts, and start delegating in Codex.</p>
      </header>
      <div className={styles.layout}>
        <nav className={styles.nav} aria-label="Setup sections" data-demo-anim="left">
          {sections.map(([id, label]) => (
            <a key={id} href={`#setup-${id}`} onClick={jumpToSection}>{label}</a>
          ))}
        </nav>
        <article
          className={styles.guide}
          aria-label="Setup instructions"
          tabIndex={0}
          data-demo-anim="right"
        >
          <section id="setup-start">
            <h3 tabIndex={-1}>Before you start</h3>
            <p>Use <strong>Try Demo</strong> to run the hosted browser demo with your microphone. To install the private agent on your own Sprite, <a href={installerPath} download>download the self-contained NOX installer</a> and run it in an interactive terminal with Python 3.11 or newer.</p>
            <Command label="Run on your computer">{installerUrl ? `curl --fail --location --remote-name "${installerUrl}"
python3 setup-nox.py` : "python3 setup-nox.py"}</Command>
            <Note title="Your setup stays on your Sprite">
              The private agent uses Fly, ChatGPT, and GitHub. If you select Discord outreach and SIP fallback, the wizard also asks for Discord, Telnyx, and Deepgram. Enter provider keys and bot tokens in Fly’s connector setup.
            </Note>
          </section>

          <section id="setup-sprite">
            <h3 tabIndex={-1}>1. Fly account and Sprite</h3>
            <p>The wizard checks for Fly CLI and installs it with your approval if needed. Sign in to Fly if prompted, then choose the organization and Sprite that will run NOX. You can reuse a Sprite or approve creating a new one. The wizard transfers the NOX release to the selected Sprite.</p>
            <p className={styles.links}><a href={flyDashboard}>Fly dashboard</a><a href="https://fly.io/docs/flyctl/install/">Install Fly CLI</a><a href="https://docs.fly.io/sprites/quickstart">Sprites quickstart</a></p>
          </section>

          <section id="setup-accounts">
            <h3 tabIndex={-1}>2. Codex and GitHub sign-in</h3>
            <ul>
              <li><strong>Codex.</strong> The wizard checks for a saved ChatGPT login inside the Sprite. If needed, follow the device code flow or choose standard browser login. Device code sign-in may need to be enabled in your ChatGPT settings or by your workspace administrator.</li>
              <li><strong>GitHub.</strong> Authorize GitHub CLI inside the Sprite for cloning and pushing branches. In Fly, connect GitHub and grant the selected Sprite access to read issues and create pull requests. The wizard configures Git credentials and asks for an <code>OWNER/REPO</code> to verify.</li>
            </ul>
            <p>When the checks pass, the wizard installs the Codex skills and verifies NOX’s private background service. For the private agent alone, continue to <a href="#setup-first-task" onClick={jumpToSection}>Your first task</a>. The next steps apply if you chose outreach and SIP fallback.</p>
            <p className={styles.links}><a href="https://learn.chatgpt.com/docs/auth">Codex sign-in</a><a href="https://cli.github.com/manual/gh_auth_login">GitHub CLI sign-in</a><a href={flyConnectors}>Fly connector access</a></p>
          </section>

          <section id="setup-discord">
            <h3 tabIndex={-1}>3. Discord bot and connector</h3>
            <p>Create or reuse a bot in the Discord Developer Portal. For server outreach, use the bot’s installation link to invite it to your server. Give it <strong>View Channel, Send Messages, and Read Message History</strong> in the channel you intend to use. Enable Message Content Intent if Discord withholds reply text.</p>
            <p>Store the bot token in Fly and grant the Sprite access to the connector. Step 6 checks bot identity and verifies the destination you select.</p>
            <Note title="If the built-in connector blocks DMs">
              Use a Fly Custom API connector with base URL <code>https://discord.com</code>, <code>Authorization</code> header authentication, and the <code>Bot</code> prefix. The connector must allow the bot to open DMs and send and read messages in the resulting channel.
            </Note>
            <p className={styles.links}><a href="https://discord.com/developers/applications">Discord Developer Portal</a><a href="https://docs.discord.com/developers/bots/overview">Bot setup and invites</a><a href="https://docs.fly.io/sprites/api/2026-12-01/connectors/create-a-custom-api-connector">Fly Custom API connector</a></p>
          </section>

          <section id="setup-providers">
            <h3 tabIndex={-1}>4. Telnyx and Deepgram</h3>
            <ul>
              <li><strong>Telnyx</strong> places the SIP call. Add or reuse a Telnyx API key in Fly and grant the Sprite access. Have an approved caller ID ready. If you need to create a Voice API Call Control application, get your callback in step 5 first.</li>
              <li><strong>Deepgram</strong> generates the spoken question and transcribes the reply. Create or reuse a project API key in the Deepgram console, put it in the Fly connector, and grant access to the Sprite.</li>
            </ul>
            <Note title="Save the connector grant in Fly">
              Opening the setup link doesn’t grant access by itself. Save the connector and the selected Sprite’s access policy, then return to the wizard so it can check again.
            </Note>
            <p className={styles.links}><a href={telnyxPortal}>Telnyx Mission Control</a><a href="https://developers.telnyx.com/docs/voice/programmable-voice/voice-api-fundamentals">Telnyx Voice API setup</a><a href="https://console.deepgram.com/">Deepgram console</a><a href="https://developers.deepgram.com/docs/create-additional-api-keys">Create a Deepgram key</a></p>
          </section>

          <section id="setup-receiver">
            <h3 tabIndex={-1}>5. Public HTTPS callbacks</h3>
            <p>The wizard prints the exact callback URLs for your Sprite. Use the <code>/telnyx</code> URL in your Call Control application's <strong>Webhook URL</strong> field. Keep the application ID for step 6.</p>
            <p>After NOX starts, save the <code>/discord/interactions</code> URL under <strong>General Information → Interactions Endpoint URL</strong> in the Discord Developer Portal. Discord verifies the callback when you save.</p>
            <p className={styles.links}><a href={flyDashboard}>Find your Sprite’s service URL</a><a href="https://docs.fly.io/sprites/concepts/services">Fly service URLs</a></p>
          </section>

          <section id="setup-settings">
            <h3 tabIndex={-1}>6. Discord destination, contact policy, and SIP</h3>
            <p>The wizard reuses valid saved settings. For a fresh setup, prepare these values:</p>
            <ul>
              <li><strong>Discord.</strong> Copy your user ID with Developer Mode and the application public key from General Information. Choose a server channel or DM. For server outreach, provide the channel ID or channel link. For DM verification, the wizard asks before opening an empty conversation.</li>
              <li><strong>Contact policy.</strong> Confirm your time zone and the hours when NOX can contact you. The defaults allow three Discord messages and one call per day, with a 15-minute cooldown and reply window.</li>
              <li><strong>SIP.</strong> Provide the full <code>sip:user@host</code> address of your registered SIP client, the Call Control application ID, an approved E.164 caller ID, and the Telnyx webhook signing <strong>public key</strong> from <strong>Keys &amp; Credentials → Public Key</strong>.</li>
            </ul>
            <p>If the connector can list Telnyx applications or caller numbers, the wizard offers them for selection. If reads are denied, use the values from Mission Control. After verification, the wizard saves the contact policy and voice settings privately on the Sprite.</p>
            <Note title="The signing public key and the API key have different uses">
              Enter the signing public key in the wizard so NOX can verify Telnyx callbacks. Keep the Telnyx API key in Fly’s connector.
            </Note>
            <p className={styles.links}><a href="https://support.discord.com/hc/en-us/articles/206346498">Find Discord IDs</a><a href="https://support-v2.telnyx.com/en/articles/6988813-verified-numbers">Telnyx verified numbers</a><a href="https://support-v2.telnyx.com/en/articles/4334722-how-to-leverage-webhooks">Telnyx webhook signing</a><a href="https://www.linphone.org/">Linphone SIP client</a></p>
          </section>

          <section id="setup-verify">
            <h3 tabIndex={-1}>7. Verify and open NOX</h3>
            <p>For outreach and SIP fallback, the wizard checks both HTTPS routes, verifies synthetic WebSocket media, and tests Deepgram speech and transcription. It saves the approved settings, restarts NOX, and asks you to confirm the callback URLs are saved in the provider portals.</p>
            <Note title="Setup verification makes no call">
              Look for <code>https_receiver_verified: true</code>, <code>public_media_verified: true</code>, <code>deepgram_verified: true</code>, and <code>dial_requested: false</code>. Live ringing requires a call.
            </Note>
            <p>Choose <strong>Open a fresh Codex session</strong>. The wizard uses <code>codex --no-daemon</code> so the terminal chat has its own app server. Use the same command when opening Codex later from the Sprite shell.</p>
          </section>

          <section id="setup-first-task">
            <h3 tabIndex={-1}>Your first task</h3>
            <Command label="Example prompt in Codex">{`Use NOX to implement https://github.com/OWNER/REPO/issues/42 and open a PR.`}</Command>
            <p>Approve the issue scope and test command if Codex asks. Answer clarifications in Codex or through your configured outreach route.</p>
            <p>If you enabled outreach, reply directly to the Discord question or wait for the SIP fallback. After a call, choose <strong>YES</strong> to accept the interpreted reply or <strong>Other</strong> to type a correction.</p>
          </section>

          <section id="setup-troubleshoot">
            <h3 tabIndex={-1}>Troubleshooting</h3>
            <ul>
              <li><strong>Missing or restricted connector.</strong> Follow the wizard’s Fly link, check the account and Sprite grant, and save. A connected connector can still deny individual API routes.</li>
              <li><strong>Callback check fails.</strong> Confirm the exact URL and path shown by the wizard. New Telnyx endpoints use port 8082, existing ones may use 8080, and Discord uses 8081. Keep the control service private.</li>
              <li><strong>Codex reopens a read-only conversation.</strong> Start it with <code>codex --no-daemon</code> inside the Sprite.</li>
              <li><strong>Setup was interrupted.</strong> Run <code>python3 setup-nox.py</code> again with the same Sprite. It rechecks existing logins, connectors, and saved settings.</li>
            </ul>
            <p>For a readiness check inside the Sprite, run <code>~/.local/bin/nox doctor --connectors</code>.</p>
            <p className={styles.links}><a href={`${project}#install-on-the-sprite`}>Project install instructions</a><a href="https://docs.fly.io/sprites/sprites-2/troubleshooting">Sprite troubleshooting</a><a href="https://learn.chatgpt.com/docs/cli/reference">Codex CLI reference</a></p>
          </section>
        </article>
      </div>
    </div>
  );
}

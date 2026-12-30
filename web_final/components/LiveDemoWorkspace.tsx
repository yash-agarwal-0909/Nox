"use client";

import { ArrowUpRight, ChevronDown, FileText } from "lucide-react";
import { useEffect, useRef, useState, type FormEvent } from "react";
import DemoVoiceReply from "./DemoVoiceReply";
import DemoGlassOrb from "./DemoGlassOrb";
import { voicePresentation, type BrowserVoice } from "./demo-voice-state";
import {
  DEFAULT_BRIEF, DemoApiError, demoApi, errorMessage, idempotencyKey, setDemoAccess, startRequest,
  type DemoRun, type DemoSite, type DemoStatus,
} from "./live-demo-api";
import styles from "./live-demo.module.css";

const RUN_STORAGE_KEY = "pem-active-proposal-demo";
const timeline: [DemoStatus, string][] = [
  ["questioning", "Read the issue"],
  ["voicing", "Prepare question audio"],
  ["awaiting_reply", "Receive your reply"],
  ["planning", "Write the proposal"],
  ["publishing", "Open the pull request"],
];

function rememberRun(id: string | null) {
  try {
    if (id) sessionStorage.setItem(RUN_STORAGE_KEY, id);
    else sessionStorage.removeItem(RUN_STORAGE_KEY);
  } catch {
    // The demo can still run in browsers that disable session storage.
  }
}

export default function LiveDemoWorkspace({ active }: { active: boolean }) {
  const [site, setSite] = useState<DemoSite | null>(null);
  const [loadError, setLoadError] = useState("");
  const [needsAccess, setNeedsAccess] = useState(false);
  const [accessInput, setAccessInput] = useState("");
  const [loadAttempt, setLoadAttempt] = useState(0);
  const [issue, setIssue] = useState<number | null>(null);
  const [brief, setBrief] = useState(DEFAULT_BRIEF);
  const [run, setRun] = useState<DemoRun | null>(null);
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState("");
  const [voice, setVoice] = useState<BrowserVoice>("preparing");
  const analyser = useRef<AnalyserNode | null>(null);
  const [orbControl, setOrbControl] = useState<HTMLDivElement | null>(null);
  const requestKey = useRef("");
  const restored = useRef(false);
  const resultHeading = useRef<HTMLHeadingElement>(null);
  const runId = run?.id;
  const polling = !!run && !run.error && run.status !== "awaiting_reply" && run.status !== "completed";

  useEffect(() => {
    if (!active || site) return;
    const controller = new AbortController();
    const load = async () => {
      try {
        if (!restored.current) {
          let lastRun = null;
          try {
            lastRun = sessionStorage.getItem(RUN_STORAGE_KEY);
          } catch {
            // Session restoration is optional.
          }
          if (lastRun && /^[a-f0-9]{32}$/.test(lastRun)) {
            try {
              setRun(await demoApi<DemoRun>(`/runs/${lastRun}`, undefined, controller.signal));
            } catch (error) {
              if (!(error instanceof DemoApiError) || error.status !== 404) throw error;
              rememberRun(null);
            }
          }
          restored.current = true;
        }
        const result = await demoApi<DemoSite>("/site", undefined, controller.signal);
        const preferred = result.issues.find((entry) => entry.number === result.example_issue);
        setSite(preferred ? {
          ...result, issues: [preferred, ...result.issues.filter((entry) => entry.number !== preferred.number)],
        } : result);
        setIssue((preferred ?? result.issues[0])?.number ?? null);
        setNeedsAccess(false);
        setLoadError("");
      } catch (error) {
        if (!controller.signal.aborted) {
          setNeedsAccess(error instanceof DemoApiError && error.status === 401);
          setLoadError(errorMessage(error));
        }
      }
    };
    void load();
    return () => controller.abort();
  }, [active, loadAttempt, site]);

  useEffect(() => {
    if (!active || !runId || !polling) return;
    const controller = new AbortController();
    let timer: number;
    async function refresh() {
      try {
        const current = await demoApi<DemoRun>(`/runs/${runId}`, undefined, controller.signal);
        if (controller.signal.aborted) return;
        setFeedback("");
        setRun(current);
        if (current.error || current.status === "awaiting_reply" || current.status === "completed") return;
      } catch (error) {
        if (controller.signal.aborted) return;
        setFeedback(errorMessage(error));
        if (error instanceof DemoApiError && error.status === 404) {
          rememberRun(null);
          setRun(null);
          return;
        }
      }
      timer = window.setTimeout(refresh, 1500);
    }
    timer = window.setTimeout(refresh, 700);
    return () => {
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [active, polling, runId]);

  useEffect(() => {
    if (runId) resultHeading.current?.focus({ preventScroll: true });
  }, [runId]);

  async function start(event: FormEvent) {
    event.preventDefault();
    if (busy || issue === null || !brief.trim()) return;
    setBusy(true);
    setFeedback("");
    try {
      requestKey.current ||= idempotencyKey();
      const next = await demoApi<DemoRun>("/runs", startRequest(issue, brief, requestKey.current));
      rememberRun(next.id);
      setRun(next);
    } catch (error) {
      setFeedback(errorMessage(error));
    } finally {
      setBusy(false);
    }
  }

  async function retryRun() {
    if (!run || busy) return;
    setBusy(true);
    setFeedback("");
    try {
      setRun(await demoApi<DemoRun>(`/runs/${run.id}/retry`, {}));
    } catch (error) {
      setFeedback(errorMessage(error));
    } finally {
      setBusy(false);
    }
  }

  function newRun() {
    rememberRun(null);
    requestKey.current = "";
    setFeedback("");
    setVoice("preparing");
    setRun(null);
  }

  if (run) {
    const issueTitle = run.issue_title ?? site?.issues.find((entry) => entry.number === run.issue)?.title;
    const [orbMode, status] = voicePresentation(run, voice, Boolean(feedback));
    const currentStep = run.status === "completed" ? timeline.length : timeline.findIndex(([stage]) => stage === run.status);
    return (
      <div className={`${styles.workspace} ${styles.runWorkspace}`}>
        <header className={styles.header} data-demo-anim="down">
          <div className={styles.headerCopy}>
            <h2 className={styles.title} ref={resultHeading} tabIndex={-1}>Meet NOX.</h2>
            <p className={styles.subtitle}>One voice clarification, then a proposal PR with zero application file changes.</p>
          </div>
        </header>
        <div className={styles.runGrid}>
          <aside className={styles.runContext} aria-label="GitHub issue and agent progress" data-demo-anim="left">
            <div className={styles.runIssue}>
              <a className={styles.issueLink} href={`https://github.com/${run.repository}/issues/${run.issue}`}
                target="_blank" rel="noreferrer">
                {run.repository} <ArrowUpRight size={14} aria-hidden="true" />
              </a>
              <h3 className={styles.runIssueTitle} title={issueTitle}>{issueTitle ?? `Issue #${run.issue}`}</h3>
              {issueTitle && <span className={styles.runIssueNumber}>Issue #{run.issue}</span>}
            </div>
            <ol className={styles.timeline} aria-label="Execution progress">
              {timeline.map(([stage, text], index) => (
                <li key={stage} aria-current={index === currentStep ? "step" : undefined}
                  data-step={index < currentStep ? "done" : index === currentStep ? "current" : "pending"}>
                  <span aria-hidden="true" />{text}
                </li>
              ))}
            </ol>
            <p className={styles.runProviders}>Deepgram speech <span aria-hidden="true">·</span> Fly.io Sprites</p>
          </aside>
          <section className={styles.runVoice} aria-label="NOX voice session" data-demo-anim="right">
            <div className={styles.orbStage}>
              <div className={styles.orbInteraction}>
                <DemoGlassOrb mode={orbMode} active={active} analyser={analyser} />
                <div ref={setOrbControl} className={styles.orbControl} />
              </div>
              {orbMode === "idle" && voice === "reply" ? (
                <div className={styles.orbInvitation} role="status">
                  <h3>Your turn.</h3>
                  <p>Tap the orb to speak</p>
                </div>
              ) : (
                <p className={styles.orbStatus} role="status" data-mode={orbMode}><span />{status}</p>
              )}
            </div>
            <div className={styles.voiceContent}>
              {run.status === "awaiting_reply" && run.has_audio && (
                <DemoVoiceReply key={run.id} active={active} run={run} onUpdate={setRun} onVoice={setVoice} analyser={analyser} orbControl={orbControl} />
              )}
              {(run.error || feedback) && <p className={styles.receiptError} role="alert">{feedback || run.error}</p>}
              {(run.status === "completed" || run.error) && (
                <div className={styles.receiptActions}>
                  {run.status === "completed" && run.pr_url && (
                    <a className={styles.voiceButton} href={run.pr_url} target="_blank" rel="noreferrer">
                      View pull request <ArrowUpRight size={16} aria-hidden="true" />
                    </a>
                  )}
                  {run.can_retry && (
                    <button type="button" className={styles.voiceButton} disabled={busy} onClick={() => void retryRun()}>
                      {busy ? "Retrying…" : "Retry this step"}
                    </button>
                  )}
                  <button type="button" className={styles.secondaryButton} onClick={newRun} disabled={busy}>
                    Start another demo
                  </button>
                </div>
              )}
            </div>
          </section>
        </div>
      </div>
    );
  }

  const selected = site?.issues.find((entry) => entry.number === issue);
  return (
    <div className={styles.workspace}>
      <header className={styles.header} data-demo-anim="down">
        <div className={styles.headerCopy}>
          <h2 className={styles.title}>Try the live demo</h2>
          <p className={styles.subtitle}>Pick a GitHub issue, answer the agent aloud, and see its proposal on GitHub.</p>
        </div>
        {site && (
          <a className={styles.mode} href={`https://github.com/${site.repository}/issues`} target="_blank" rel="noreferrer">
            {site.repository} <ArrowUpRight size={13} aria-hidden="true" />
          </a>
        )}
      </header>
      <div className={styles.grid}>
        <section className={styles.backlog} aria-labelledby="demo-issue-heading" data-demo-anim="left">
          <div className={styles.panelHead}>
            <h3 id="demo-issue-heading" className={styles.sectionTitle}>Choose an open issue</h3>
          </div>
          <div className={styles.issueScroller}>
            {site?.issues.length ? (
              <ul className={styles.issueList} aria-label="Open GitHub issues">
                {site.issues.map((entry) => (
                  <li key={entry.number} className={styles.issueRow}>
                    <label className={styles.issueSelect}>
                      <input
                        name="demo-issue" type="radio" checked={issue === entry.number} disabled={busy}
                        aria-label={`Select issue #${entry.number} ${entry.title}`}
                        onChange={() => {
                          requestKey.current = "";
                          setIssue(entry.number);
                        }}
                      />
                    </label>
                    <details className={styles.issueDetails}>
                      <summary className={styles.issueSummary}>
                        <span className={styles.issueTopline}>
                          <span className={styles.issueId}>#{entry.number}</span>
                          <span className={styles.issueTitle}>{entry.title}</span>
                        </span>
                        <span className={styles.issueMeta}>
                          {entry.comments} {entry.comments === 1 ? "comment" : "comments"}
                          {entry.labels.length > 0 && ` · ${entry.labels.join(", ")}`}
                        </span>
                        <ChevronDown size={15} className={styles.issueChevron} aria-hidden="true" />
                      </summary>
                      <div className={styles.issueDescription}>
                        <p className={styles.issueDescriptionBody}>{entry.body || "No description provided."}</p>
                        <a className={styles.issueLink} href={entry.url} target="_blank" rel="noreferrer">
                          Open on GitHub <ArrowUpRight size={14} aria-hidden="true" />
                        </a>
                      </div>
                    </details>
                  </li>
                ))}
              </ul>
            ) : (
              <div className={styles.emptyState}>
                <strong>{loadError || (site ? "This repository has no open issues." : "Loading the GitHub backlog…")}</strong>
                {needsAccess ? (
                  <form className={styles.requestForm} onSubmit={(event) => {
                    event.preventDefault();
                    setDemoAccess(accessInput.trim());
                    setAccessInput("");
                    setLoadAttempt((attempt) => attempt + 1);
                  }}>
                    <label className={styles.fieldLabel} htmlFor="demo-access">Demo access code</label>
                    <input id="demo-access" className={styles.promptInput} type="password" autoComplete="off"
                      required maxLength={128} value={accessInput} onChange={(event) => setAccessInput(event.target.value)} />
                    <button className={styles.secondaryButton} type="submit">Unlock demo</button>
                  </form>
                ) : (loadError || site) && (
                  <button type="button" className={styles.secondaryButton} onClick={() => {
                    setLoadError("");
                    setSite(null);
                    setLoadAttempt((attempt) => attempt + 1);
                  }}>Reload issues</button>
                )}
              </div>
            )}
          </div>
        </section>
        <aside className={styles.brief} aria-labelledby="demo-brief-heading" data-demo-anim="right">
          <div className={styles.panelHead}>
            <h3 id="demo-brief-heading" className={styles.sectionTitle}>Proposal brief</h3>
          </div>
          <div className={styles.proposalNotice}>
            <FileText size={18} aria-hidden="true" />
            <div>
              <strong>Proposal only · Zero code changes</strong>
              <p>The pull request describes the approach. The agent makes no file edits, even if the brief asks for implementation.</p>
            </div>
          </div>
          <form className={styles.requestForm} onSubmit={(event) => void start(event)}>
            <label className={styles.fieldLabel} htmlFor="demo-prompt">What should the proposal focus on?</label>
            <textarea
              id="demo-prompt" className={styles.promptInput} rows={4} maxLength={2000}
              required value={brief} disabled={busy}
              onChange={(event) => {
                requestKey.current = "";
                setBrief(event.target.value);
              }}
            />
            <button type="submit" className={styles.submitButton} disabled={busy || !selected || !brief.trim()}>
              {busy ? "Starting the agent…" : "Start voice demo"}
            </button>
            {feedback && <p className={styles.receiptError} role="alert">{feedback}</p>}
          </form>
        </aside>
      </div>
    </div>
  );
}

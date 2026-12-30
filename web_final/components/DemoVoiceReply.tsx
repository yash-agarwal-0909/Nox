"use client";

import { ArrowUp, MessageCircle, Mic, Pause, Play, RotateCcw, Square } from "lucide-react";
import { createPortal } from "react-dom";
import { useCallback, useEffect, useRef, useState, type RefObject } from "react";
import { demoApi, DemoApiError, demoHeaders, errorMessage, type DemoRun } from "./live-demo-api";
import type { BrowserVoice } from "./demo-voice-state";
import styles from "./live-demo.module.css";

const RECORDING_SECONDS = 30;
const RECORDING_TYPES = ["audio/webm;codecs=opus", "audio/ogg;codecs=opus", "audio/mp4"];
type Recording = {
  recorder: MediaRecorder;
  stream: MediaStream;
  timer: number;
  input?: MediaStreamAudioSourceNode;
};

function timeLabel(seconds: number) {
  const whole = Math.floor(seconds);
  return `${Math.floor(whole/60)}:${String(whole % 60).padStart(2, "0")}`;
}

export default function DemoVoiceReply({
  active, run, onUpdate, onVoice, analyser, orbControl,
}: {
  active: boolean;
  run: DemoRun;
  onUpdate: (run: DemoRun) => void;
  onVoice: (state: BrowserVoice) => void;
  analyser: RefObject<AnalyserNode | null>;
  orbControl: HTMLDivElement | null;
}) {
  const [audioUrl, setAudioUrl] = useState("");
  const [audioError, setAudioError] = useState("");
  const [audioAttempt, setAudioAttempt] = useState(0);
  const [mode, setMode] = useState<"idle" | "permission" | "recording" | "sending" | "confirming">("idle");
  const [seconds, setSeconds] = useState(0);
  const [failure, setFailure] = useState("");
  const [recorded, setRecorded] = useState<Blob | null>(null);
  const recording = useRef<Recording | null>(null);
  const microphoneRequest = useRef(0);
  const player = useRef<HTMLAudioElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const graph = useRef<{ context: AudioContext; playback: AnalyserNode; microphone: AnalyserNode; source?: MediaElementAudioSourceNode } | null>(null);
  const [playback, setPlayback] = useState<BrowserVoice>("preparing");
  const [heardQuestion, setHeardQuestion] = useState(false);
  const busy = mode !== "idle";
  const recordingReply = mode === "recording";
  const playingQuestion = playback === "speaking" || playback === "buffering";
  const canRecord = heardQuestion && ["ready", "paused", "reply"].includes(playback) && !audioError && !busy;
  const showMicrophone = active && !run.error && (recordingReply || canRecord);
  const microphoneLabel = recordingReply ? "Stop and transcribe"
    : recorded || run.transcript_id ? "Record again" : "Record reply";

  const disposeRecorder = useCallback(() => {
    microphoneRequest.current += 1;
    const current = recording.current;
    recording.current = null;
    if (!current) return;
    window.clearInterval(current.timer);
    current.input?.disconnect();
    analyser.current = null;
    if (current.recorder.state !== "inactive") current.recorder.stop();
    current.stream.getTracks().forEach((track) => track.stop());
  }, [analyser]);

  function audioGraph() {
    if (graph.current) return graph.current;
    if (typeof AudioContext === "undefined") return null;
    try {
      const context = new AudioContext();
      const playback = context.createAnalyser();
      const microphone = context.createAnalyser();
      for (const node of [playback, microphone]) {
        node.fftSize = 512;
        node.smoothingTimeConstant = 0.77;
      }
      playback.connect(context.destination);
      graph.current = { context, playback, microphone };
      return graph.current;
    } catch {
      return null;
    }
  }

  const play = useCallback(async (replay = false) => {
    const audio = player.current;
    if (!audio?.getAttribute("src")) return;
    setFailure("");
    if (replay) audio.currentTime = 0;
    try {
      const nodes = audioGraph();
      if (nodes && !nodes.source) {
        nodes.source = nodes.context.createMediaElementSource(audio);
        nodes.source.connect(nodes.playback);
      }
      if (nodes?.context.state === "suspended") void nodes.context.resume().catch(() => {});
      await audio.play();
    } catch (error) {
      if (error instanceof DOMException && ["NotAllowedError", "AbortError"].includes(error.name)) return;
      setAudioError("The question audio couldn't play. Reload the audio to try again.");
    }
  }, []);

  useEffect(() => {
    onVoice(audioError || failure ? "error" : mode === "recording" ? "listening"
      : mode === "permission" ? "permission" : mode === "sending" || mode === "confirming" ? "processing" : playback);
  }, [audioError, failure, mode, onVoice, playback]);

  useEffect(() => () => {
    analyser.current = null;
    const nodes = graph.current;
    graph.current = null;
    if (nodes) {
      nodes.source?.disconnect();
      nodes.playback.disconnect();
      nodes.microphone.disconnect();
      void nodes.context.close().catch(() => {});
    }
  }, [analyser]);

  useEffect(() => {
    if (audioUrl && active && navigator.userActivation?.hasBeenActive) void play();
  }, [active, audioUrl, play]);

  useEffect(() => {
    if (!active) {
      player.current?.pause();
      analyser.current = null;
      setMode((value) => value === "recording" || value === "permission" ? "idle" : value);
    }
    return disposeRecorder;
  }, [active, analyser, disposeRecorder]);

  useEffect(() => {
    if (!active) return;
    const controller = new AbortController();
    let objectUrl: string | undefined;
    setAudioUrl("");
    setAudioError("");
    setPlayback("preparing");
    fetch(`/api/demo/runs/${run.id}/audio`, { headers: demoHeaders(), cache: "no-store", signal: controller.signal })
      .then(async (response) => {
        if (!response.ok || !response.headers.get("Content-Type")?.startsWith("audio/")) {
          throw new Error("The question audio couldn't load. Try playing it again.");
        }
        const blob = await response.blob();
        if (!controller.signal.aborted) {
          objectUrl = URL.createObjectURL(blob);
          setAudioUrl(objectUrl);
        }
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) setAudioError(errorMessage(error));
      });
    return () => {
      controller.abort();
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [active, audioAttempt, run.id]);

  async function sendRecording(blob: Blob) {
    setMode("sending");
    setFailure("");
    setRecorded(blob);
    try {
      onUpdate(await demoApi<DemoRun>(`/runs/${run.id}/transcription`, blob));
      setRecorded(null);
    } catch (error) {
      setFailure(errorMessage(error));
      if (error instanceof DemoApiError && (error.status === 415 || error.status === 422)) {
        setRecorded(null);
      }
    } finally {
      setMode("idle");
    }
  }

  async function startRecording() {
    const request = ++microphoneRequest.current;
    setFailure("");
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === "undefined") {
      setFailure("Microphone recording needs HTTPS or localhost and a browser that supports audio recording.");
      return;
    }
    player.current?.pause();
    setMode("permission");
    const nodes = audioGraph();
    if (nodes?.context.state === "suspended") void nodes.context.resume().catch(() => {});
    let stream: MediaStream | undefined;
    let input: MediaStreamAudioSourceNode | undefined;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      if (request !== microphoneRequest.current) {
        stream.getTracks().forEach((track) => track.stop());
        return;
      }
      const mimeType = RECORDING_TYPES.find((type) => MediaRecorder.isTypeSupported(type));
      const recorder = new MediaRecorder(stream, { ...(mimeType ? { mimeType } : {}), audioBitsPerSecond: 64_000 });
      const chunks: Blob[] = [];
      const started = performance.now();
      recorder.ondataavailable = (event) => {
        if (event.data.size) chunks.push(event.data);
      };
      recorder.onstop = () => {
        if (recording.current?.recorder !== recorder) return;
        disposeRecorder();
        const type = (recorder.mimeType || chunks[0]?.type || "").split(";", 1)[0];
        const blob = new Blob(chunks, { type });
        if (blob.size) void sendRecording(blob);
        else {
          setFailure("The microphone returned no audio. Record your reply again.");
          setMode("idle");
        }
      };
      recorder.onerror = () => {
        disposeRecorder();
        setFailure("The microphone recording stopped unexpectedly. Try again.");
        setMode("idle");
      };
      if (nodes) {
        input = nodes.context.createMediaStreamSource(stream);
        input.connect(nodes.microphone);
      }
      recorder.start();
      analyser.current = nodes?.microphone ?? null;
      const timer = window.setInterval(() => {
        const elapsed = Math.min(RECORDING_SECONDS, Math.floor((performance.now() - started) / 1000));
        setSeconds(elapsed);
        if (elapsed === RECORDING_SECONDS && recorder.state === "recording") recorder.stop();
      }, 200);
      recording.current = { recorder, stream, timer, input };
      setRecorded(null);
      setSeconds(0);
      setMode("recording");
      window.requestAnimationFrame(() => button.current?.focus());
    } catch (error) {
      input?.disconnect();
      stream?.getTracks().forEach((track) => track.stop());
      if (request !== microphoneRequest.current) return;
      setFailure(error instanceof DOMException && error.name === "NotAllowedError"
        ? "Allow microphone access in your browser, then record again."
        : "The microphone couldn't start. Check your input device and try again.");
      setMode("idle");
    }
  }

  async function confirmReply() {
    setMode("confirming");
    setFailure("");
    try {
      onUpdate(await demoApi<DemoRun>(`/runs/${run.id}/answer`, { transcript_id: run.transcript_id }));
    } catch (error) {
      setFailure(errorMessage(error));
    } finally {
      setMode("idle");
    }
  }

  return (
    <section className={styles.voicePanel} aria-label="Voice reply controls" aria-busy={busy}>
      <audio
        ref={player}
        preload="metadata"
        src={audioUrl || undefined}
        onLoadedMetadata={() => setPlayback((state) => state === "preparing" ? "ready" : state)}
        onPlaying={() => {
          analyser.current = graph.current?.playback ?? null;
          setPlayback("speaking");
        }}
        onWaiting={(event) => {
          if (!event.currentTarget.paused) {
            analyser.current = null;
            setPlayback("buffering");
          }
        }}
        onStalled={(event) => {
          if (!event.currentTarget.paused && event.currentTarget.readyState < 3) {
            analyser.current = null;
            setPlayback("buffering");
          }
        }}
        onPause={(event) => {
          analyser.current = null;
          if (event.currentTarget.getAttribute("src")) setPlayback(event.currentTarget.ended ? "reply" : "paused");
        }}
        onEnded={() => {
          analyser.current = null;
          setPlayback("reply");
          setHeardQuestion(true);
        }}
        onError={() => {
          analyser.current = null;
          if (audioUrl) setAudioError("The question audio couldn't play. Reload the audio to try again.");
        }}
      />
      {orbControl && showMicrophone && createPortal(
        <button ref={button} className={styles.orbRecordButton} type="button" data-recording={recordingReply}
          aria-label={microphoneLabel} onClick={() => {
            if (recordingReply) {
              const recorder = recording.current?.recorder;
              if (recorder?.state === "recording") recorder.stop();
            } else {
              void startRecording();
            }
          }}>
          {recordingReply ? <Square size={27} strokeWidth={1.4} aria-hidden="true" /> : <Mic size={31} strokeWidth={1.35} aria-hidden="true" />}
          {recordingReply && <span className={styles.orbTimer}>{timeLabel(seconds)} / 0:30</span>}
        </button>,
        orbControl,
      )}

      {audioError && <p className={styles.receiptError} role="alert">{audioError}</p>}
      <div className={styles.voiceTools} role="group" aria-label="Clarification audio">
        {audioError ? (
          <button type="button" className={styles.voiceLink} onClick={() => setAudioAttempt((attempt) => attempt+1)}>
            Reload audio
          </button>
        ) : (
          <button type="button" className={styles.voiceLink} disabled={busy || !audioUrl}
            onClick={() => {
              if (playingQuestion) player.current?.pause();
              else void play(heardQuestion && playback === "reply");
            }}>
            {playingQuestion ? <Pause size={14} strokeWidth={1.5} aria-hidden="true" />
              : playback === "reply" ? <RotateCcw size={14} strokeWidth={1.5} aria-hidden="true" /> : <Play size={14} strokeWidth={1.5} aria-hidden="true" />}
            {playingQuestion ? "Pause question" : playback === "reply" ? "Replay" : "Play question"}
          </button>
        )}
        <details className={styles.questionDisclosure}>
          <summary><MessageCircle size={14} strokeWidth={1.5} aria-hidden="true" /> Question</summary>
          <p className={styles.question}>{run.question}</p>
        </details>
      </div>
      {failure && <p className={styles.receiptError} role="alert">{failure}</p>}
      {run.transcript && mode !== "confirming" && (
        <div className={styles.replyRow}>
          <p className={styles.replyTranscript} aria-live="polite" aria-label="Your reply">{run.transcript}</p>
          {run.transcript_id && !recorded && (
            <button className={styles.sendReply} type="button" disabled={busy}
              aria-label="Send reply" onClick={() => void confirmReply()}>
              <ArrowUp size={17} strokeWidth={1.7} aria-hidden="true" />
            </button>
          )}
        </div>
      )}
      <div className={styles.voiceActions}>
        {recorded && (
          <button className={styles.voiceButton} type="button" disabled={busy} onClick={() => void sendRecording(recorded)}>
            {mode === "sending" ? "Transcribing…" : "Send recording again"}
          </button>
        )}
      </div>
    </section>
  );
}

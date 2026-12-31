import type { DemoRun } from "./live-demo-api";

export type BrowserVoice = "preparing" | "ready" | "speaking" | "buffering" | "paused" | "reply" | "permission" | "listening" | "processing" | "error";
export type OrbMode = "loading" | "speaking" | "idle" | "listening" | "processing" | "completed" | "error";

export function voicePresentation(run: DemoRun, browser: BrowserVoice, connectionError: boolean): [OrbMode, string] {
  if (run.error || connectionError) return ["error", "Connection needs attention"];
  switch (run.status) {
    case "questioning": return ["loading", "Reading the issue"];
    case "voicing": return ["loading", "Preparing the question audio"];
    case "planning": return ["loading", "Writing the proposal"];
    case "publishing": return ["loading", "Opening the pull request"];
    case "completed": return ["completed", "Pull request opened"];
    case "awaiting_reply": {
      const presentation: Record<BrowserVoice, [OrbMode, string]> = {
        preparing: ["loading", "Loading question audio"],
        ready: ["idle", "Ready to play"],
        speaking: ["speaking", "NOX is speaking"],
        buffering: ["idle", "Buffering question audio"],
        paused: ["idle", "Playback paused"],
        reply: ["idle", "Waiting for your reply"],
        permission: ["idle", "Waiting for microphone access"],
        listening: ["listening", "Listening to your reply"],
        processing: ["processing", "Processing your reply"],
        error: ["error", "Audio needs attention"],
      };
      return presentation[browser];
    }
  }
}

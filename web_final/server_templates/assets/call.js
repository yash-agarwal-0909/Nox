"use strict";

const call = document.querySelector("#call-demo");
const next = call.querySelector("#call-next");
const line = call.querySelector("#call-line");
const announcement = call.querySelector("#call-announcement");
const stages = [
  ["Incoming call", "SIP voice call", "", "Waiting for your decision", "Answer call"],
  ["Call connected", "Agent speaking", "Should notifications go to email or stay in the app?", "Waiting for your decision", "Reply · Keep them in the app"],
  ["Choice proposed", "Your reply was recognized", "In-app notifications", "Waiting for confirmation", "Confirm choice"],
  ["Decision received", "Call complete", "Got it. I’ll continue with in-app notifications.", "Original worker resumed", "Replay call"],
];
let step = 0;
next.hidden = false;
next.addEventListener("click", () => {
  step = (step + 1) % stages.length;
  const [state, detail, message, worker, action] = stages[step];
  call.dataset.step = step;
  call.querySelector("#call-state").textContent = state;
  call.querySelector("#caller-detail").textContent = detail;
  line.textContent = message;
  line.hidden = !message;
  call.querySelector("#worker-status").textContent = worker;
  next.querySelector("span").textContent = action;
  announcement.textContent = [state, detail, message, worker].filter(Boolean).join(". ");
});

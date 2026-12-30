---
name: Personal Agent
description: A personal engineering manager that can call when a coding decision needs you.
colors:
  paper: "#f5f4f0"
  surface: "#fdfcf9"
  ink: "#1d211b"
  muted: "#555951"
  rule: "#d8d8cf"
  action: "#262b24"
  olive: "#44553c"
  focus: "#52694b"
typography:
  display:
    fontFamily: "Geist, system-ui, sans-serif"
    fontSize: "clamp(3.2rem, 5.65vw, 5.4rem)"
    fontWeight: 370
    lineHeight: 0.99
    letterSpacing: "-0.04em"
  body:
    fontFamily: "Geist, system-ui, sans-serif"
    fontSize: "16px"
    lineHeight: 1.56
rounded:
  button: "8px"
  stage: "14px"
components:
  button-primary:
    backgroundColor: "{colors.action}"
    textColor: "#ffffff"
    rounded: "{rounded.button}"
    padding: "10px 17px"
    height: "45px"
---
# Personal Agent

## Overview

The browser adopts the supplied template’s warm paper, near-black type, compact floating navigation, and immersive visual stage. The incoming call gives the landing page its focus. The issue picker, owner dashboard, and setup guide use the same type and navigation with quieter surfaces for reading and working.

## Colors

| Role | Value |
| --- | --- |
| Page | `#f5f4f0` |
| Surface | `#fdfcf9` |
| Primary ink | `#1d211b` |
| Secondary text | `#555951` |
| Border | `#d8d8cf` |
| Primary control | `#262b24` |
| Olive link and focus | `#435537` and `#52694b` |

## Typography

The project serves Geist locally. Titles use weight 370 with narrow tracking, and controls use weight 630. Monospace is reserved for terminal commands and the worker symbol.

## Layout

The frame caps its content at 1160 px with fluid gutters.

## Components

- **Landing.** The headline and actions sit beside an incoming SIP call. The mobile reading order puts the headline first and keeps the illustration label above the phone. The phone steps through answer, recognized choice, explicit confirmation, and worker resumption. Waveform motion plays briefly during the connected state and stops under reduced motion. The Discord thread illustrates the linked reply procedure.
- **Demo.** The live issue list and delegation brief share a workspace. The selected example appears first. Public visitors get a durable request receipt.
- **Execution.** Place decisions above issues and results. Recorded Discord and SIP attempts have a dedicated section. Use status text alongside color and keep discussion, verification, and pull request links tied to the affected issue.
- **Setup.** Use section navigation and copyable shell commands. Installation precedes the optional browser interface and contact channels.

## Elevation & Depth

The stage photograph is a local WebP with adjacent generation provenance. Its phone and state transitions are semantic HTML and CSS. Site CSS and scripts are served by the Python bridge.

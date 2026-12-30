# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

Solo developers using their own Personal Engineering Manager, and Fly.io Hack-mas visitors exploring the workflow.

## Product purpose

Step away while a personal agent coordinates approved coding work. When an important decision blocks a worker, the manager can ask through Discord or an opted-in SIP call. The confirmed decision goes back to the original worker. GitHub delegation, verification and pull requests support that workflow.

## Operating context

Codex CLI remains the primary interface. The browser adds public issue browsing and delegation requests, plus an authenticated local view of owner-approved runs and decisions.

## Capabilities and constraints

The public surface accepts bounded requests on public GitHub issues. A request stays pending until an owner with an approved repository and issue policy reviews it. Private execution and clarification keep using the existing Unix socket and persistent state. The public site holds no Codex or connector credentials and serves no private run records. Existing Discord and optional SIP remain part of the personal installation.

## Brand commitments

Personal Agent, a personal engineering manager. Use the supplied template in `source/` as the visual foundation. Lead with an incoming call, show Discord and the worker resuming after a confirmed answer, and label every illustration.

## Evidence on hand

README.md, PROGRESS.md, the specification, and the existing project code describe the verified workflow. The historical test repository requires GitHub access. The public issue picker uses live, unauthenticated GitHub metadata.

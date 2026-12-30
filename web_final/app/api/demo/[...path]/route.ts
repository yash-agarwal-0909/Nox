import { NextRequest } from "next/server";
import { timingSafeEqual } from "node:crypto";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

const GET_PATH = /^(site|runs\/[a-f0-9]{32}(\/audio)?)$/;
const POST_PATH = /^runs(\/[a-f0-9]{32}\/(transcription|answer|retry))?$/;
const AUDIO_TYPES = new Set(["audio/webm", "audio/ogg", "audio/mp4", "audio/wav"]);

function error(message: string, status: number) {
  return Response.json({ error: message }, { status });
}

async function boundedBody(request: NextRequest, limit: number) {
  const reader = request.body?.getReader();
  if (!reader) return new Uint8Array();
  const chunks: Uint8Array[] = [];
  let length = 0;
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    length += value.byteLength;
    if (length > limit) {
      await reader.cancel().catch(() => undefined);
      return null;
    }
    chunks.push(value);
  }
  const bytes = new Uint8Array(length);
  let offset = 0;
  for (const chunk of chunks) {
    bytes.set(chunk, offset);
    offset += chunk.byteLength;
  }
  return bytes;
}

async function proxy(
  request: NextRequest,
  context: { params: Promise<{ path: string[] }> },
) {
  const path = (await context.params).path.join("/");
  const post = request.method === "POST";
  if (!(post ? POST_PATH : GET_PATH).test(path)) {
    return error("The demo endpoint was not found.", 404);
  }
  const code = process.env.PERSONAL_AGENT_DEMO_ACCESS_CODE;
  if (code) {
    const given = Buffer.from(request.headers.get("x-nox-demo-access") ?? "");
    const expected = Buffer.from(code);
    if (given.length !== expected.length || !timingSafeEqual(given, expected)) {
      return error("Enter the live demo access code.", 401);
    }
  }
  const token = process.env.PERSONAL_AGENT_DEMO_TOKEN;
  if (!token) return error("The live demo connection has not been configured.", 503);

  try {
    const target = new URL(`/api/demo/${path}`, process.env.PERSONAL_AGENT_DEMO_URL ?? "http://127.0.0.1:8767");
    const headers = new Headers({ Authorization: `Bearer ${token}` });
    let body: ArrayBuffer | undefined;
    if (post) {
      const origin = request.headers.get("origin");
      const host = request.headers.get("host") ?? request.nextUrl.host;
      if (!origin || ![`http://${host}`, `https://${host}`, request.nextUrl.origin].includes(origin)
          || request.headers.get("sec-fetch-site") === "cross-site") {
        return error("Submit from the live demo website.", 403);
      }
      const audio = path.endsWith("/transcription");
      const contentType = request.headers.get("content-type")?.split(";", 1)[0].trim().toLowerCase() ?? "";
      if (audio ? !AUDIO_TYPES.has(contentType) : contentType !== "application/json") {
        return error(audio ? "Record a supported audio reply." : "Send a JSON demo request.", 415);
      }
      const bytes = await boundedBody(request, audio ? 2 * 1024 * 1024 : 10_000);
      if (!bytes) return error(audio ? "Record a reply of up to 30 seconds." : "The demo request is too large.", 413);
      body = bytes.buffer;
      headers.set("Content-Type", contentType);
      headers.set("Origin", target.origin);
    }

    const response = await fetch(target, {
      method: request.method, headers, body, cache: "no-store", redirect: "error",
      signal: AbortSignal.timeout(30_000),
    });
    const contentType = response.headers.get("Content-Type") ?? "application/json";
    return new Response(response.body, {
      status: response.status,
      headers: { "Content-Type": contentType, "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff" },
    });
  } catch {
    return error("Couldn't reach the live demo agent. Try again.", 503);
  }
}

export { proxy as GET, proxy as POST };

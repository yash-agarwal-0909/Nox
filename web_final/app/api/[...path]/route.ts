const upstreamBase =
  process.env.PERSONAL_AGENT_WEB_URL ??
  process.env.PERSONAL_AGENT_API_URL ??
  "http://127.0.0.1:8765";

export const dynamic = "force-dynamic";

async function proxy(
  request: Request,
  context: { params: Promise<{ path: string[] }> },
) {
  const { path } = await context.params;
  const target = new URL(`/api/${path.map(encodeURIComponent).join("/")}`, upstreamBase);
  target.search = new URL(request.url).search;

  const headers = new Headers({ Accept: "application/json" });
  const authorization = request.headers.get("authorization");
  if (authorization) headers.set("Authorization", authorization);

  let body: string | undefined;
  if (request.method === "POST") {
    headers.set("Content-Type", request.headers.get("content-type") ?? "application/json");
    headers.set("Origin", target.origin);
    body = await request.text();
  }

  try {
    const response = await fetch(target, {
      method: request.method,
      headers,
      body,
      cache: "no-store",
    });
    const payload = await response.text();
    return new Response(payload, {
      status: response.status,
      headers: {
        "Content-Type": response.headers.get("content-type") ?? "application/json; charset=utf-8",
        "Cache-Control": "no-store",
      },
    });
  } catch {
    return Response.json(
      { error: "Could not connect to the workspace. Check the local agent and retry." },
      { status: 503, headers: { "Cache-Control": "no-store" } },
    );
  }
}

export { proxy as GET, proxy as POST };

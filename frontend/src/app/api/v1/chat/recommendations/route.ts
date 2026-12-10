const FASTAPI_BASE_URL =
  process.env.FASTAPI_BASE_URL?.replace(/\/$/, "") ?? "http://127.0.0.1:8000";

export async function GET(request: Request) {
  const { search } = new URL(request.url);
  const upstream = await fetch(`${FASTAPI_BASE_URL}/api/v1/chat/recommendations${search}`, {
    headers: { Accept: "text/event-stream", "Accept-Encoding": "identity" },
    signal: request.signal,
    cache: "no-store",
  });

  return new Response(upstream.body, {
    status: upstream.status,
    headers: {
      "Content-Type": upstream.headers.get("Content-Type") ?? "application/json",
      "Cache-Control": "no-cache, no-transform",
      "X-Accel-Buffering": "no",
    },
  });
}

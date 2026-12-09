export const dynamic = "force-dynamic";
export const runtime = "nodejs";

const FASTAPI_BASE_URL =
  process.env.FASTAPI_BASE_URL?.replace(/\/$/, "") ?? "http://127.0.0.1:8000";

export async function POST(
  req: Request,
  context: { params: Promise<{ id: string }> },
) {
  const { id } = await context.params;
  const body = await req.text();

  const upstream = await fetch(
    `${FASTAPI_BASE_URL}/api/v1/conversations/${encodeURIComponent(id)}/turns`,
    {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Accept: "text/event-stream",
        "Accept-Encoding": "identity",
      },
      body,
      signal: req.signal,
      cache: "no-store",
    },
  );

  if (!upstream.ok || !upstream.body) {
    const errorText = await upstream.text();
    return new Response(errorText, {
      status: upstream.status,
      headers: {
        "Content-Type": upstream.headers.get("content-type") ?? "application/json",
      },
    });
  }

  const upstreamReader = upstream.body.getReader();
  const stream = new ReadableStream<Uint8Array>({
    async pull(controller) {
      const { done, value } = await upstreamReader.read();
      if (done) {
        controller.close();
        return;
      }
      controller.enqueue(value);
    },
    cancel() {
      void upstreamReader.cancel();
    },
  });

  return new Response(stream, {
    status: upstream.status,
    headers: {
      "Content-Type": "text/event-stream; charset=utf-8",
      "Cache-Control": "no-cache, no-transform",
      Connection: "keep-alive",
      "X-Accel-Buffering": "no",
    },
  });
}

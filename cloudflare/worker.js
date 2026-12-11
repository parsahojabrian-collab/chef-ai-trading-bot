// Cloudflare Worker in front of the CHEF bot.
//
// Telegram posts updates to https://<public host>/telegram/webhook ; this Worker forwards
// only that path and the health path to the origin server. The secret itself is checked by
// the origin, so the Worker never needs to know it.

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const path = url.pathname;

    const isHealth = request.method === "GET" && (path === "/" || path === "/healthz");
    const isWebhook = request.method === "POST" && path === env.WEBHOOK_PATH;

    if (!isHealth && !isWebhook) {
      return new Response("not found", { status: 404 });
    }

    const target = new URL(isWebhook ? env.WEBHOOK_PATH : "/healthz", env.ORIGIN_URL);
    try {
      const upstream = await fetch(target.toString(), {
        method: request.method,
        headers: request.headers,
        body: isWebhook ? request.body : undefined,
      });
      return new Response(upstream.body, {
        status: upstream.status,
        headers: {
          "content-type": upstream.headers.get("content-type") || "application/json",
        },
      });
    } catch (error) {
      return new Response(JSON.stringify({ status: "origin_unreachable" }), {
        status: 502,
        headers: { "content-type": "application/json" },
      });
    }
  },
};

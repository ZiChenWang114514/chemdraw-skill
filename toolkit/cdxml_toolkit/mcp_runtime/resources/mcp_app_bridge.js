
const mcpHost = (() => {
  const embedded = Boolean(window.parent && window.parent !== window);
  const pending = new Map();
  const handlers = { "tool-result": [], "tool-input": [], "host-context": [] };
  let nextId = 1;
  let context = {};
  function post(msg) {
    if (!embedded) return;
    try { window.parent.postMessage(msg, "*"); } catch (_e) {}
  }
  function notify(method, params) { post({ jsonrpc: "2.0", method, params: params || {} }); }
  function request(method, params) {
    if (!embedded) return Promise.reject(new Error("not embedded in an MCP Apps host"));
    const id = nextId++;
    post({ jsonrpc: "2.0", id, method, params: params || {} });
    return new Promise((resolve, reject) => pending.set(id, { resolve, reject }));
  }
  function emit(kind, value) {
    for (const fn of handlers[kind]) {
      try { fn(value); } catch (err) { console.error(err); }
    }
  }
  function mergeContext(ctx) {
    if (!ctx || typeof ctx !== "object") return;
    context = { ...context, ...ctx };
    emit("host-context", context);
  }
  function resultPayload(params) {
    if (!params || typeof params !== "object") return null;
    if (params.structuredContent && typeof params.structuredContent === "object") return params.structuredContent;
    for (const item of Array.isArray(params.content) ? params.content : []) {
      if (item && item.type === "text" && typeof item.text === "string") {
        try { return JSON.parse(item.text); } catch (_e) {}
      }
    }
    return null;
  }
  window.addEventListener("message", (ev) => {
    if (ev.source !== window.parent) return;
    const m = ev.data;
    if (!m || typeof m !== "object" || m.jsonrpc !== "2.0") return;
    if (m.id !== undefined && m.method === undefined) {
      const waiter = pending.get(m.id);
      if (!waiter) return;
      pending.delete(m.id);
      if (m.error) waiter.reject(m.error); else waiter.resolve(m.result);
      return;
    }
    switch (m.method) {
      case "ui/notifications/tool-result": emit("tool-result", resultPayload(m.params)); break;
      case "ui/notifications/tool-input": emit("tool-input", (m.params && m.params.arguments) || {}); break;
      case "ui/notifications/host-context-changed": mergeContext(m.params); break;
      default:
        if (m.id !== undefined) {
          const known = m.method === "ui/resource-teardown" || m.method === "ping";
          post(known ? { jsonrpc: "2.0", id: m.id, result: {} }
                     : { jsonrpc: "2.0", id: m.id, error: { code: -32601, message: "Method not found" } });
        }
    }
  });
  let lastHeight = 0;
  function reportSize() {
    const height = Math.ceil(document.documentElement.getBoundingClientRect().height);
    if (!height || height === lastHeight) return;
    lastHeight = height;
    notify("ui/notifications/size-changed", { height });
  }
  function start(appInfo) {
    if (!embedded) return;
    request("ui/initialize", { appInfo, appCapabilities: {}, protocolVersion: "__PROTOCOL__" })
      .then((result) => {
        mergeContext(result && result.hostContext);
        notify("ui/notifications/initialized", {});
        reportSize();
      })
      .catch((err) => console.warn("MCP Apps handshake failed", err));
    if (typeof ResizeObserver !== "undefined") new ResizeObserver(reportSize).observe(document.documentElement);
  }
  // Preferred view height: the host's fixed container height, else the default capped by its maxHeight.
  function fitHeight(preferred) {
    const dims = context.containerDimensions || {};
    if (typeof dims.height === "number" && dims.height > 0) return dims.height;
    if (typeof dims.maxHeight === "number" && dims.maxHeight > 0) return Math.min(preferred, dims.maxHeight);
    return preferred;
  }
  return {
    embedded,
    start,
    fitHeight,
    reportSize,
    get context() { return context; },
    on(kind, fn) { handlers[kind].push(fn); },
    sendMessage(text) {
      return request("ui/message", { role: "user", content: [{ type: "text", text }] });
    },
  };
})();

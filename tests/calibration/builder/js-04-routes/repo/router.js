// A tiny router: exact paths only, for now.

export function matchRoute(pattern, path) {
  return pattern === path ? {} : null;
}

export function createRouter() {
  const routes = [];
  return {
    add(method, pattern, handler) {
      routes.push({ method, pattern, handler });
    },
    find(method, path) {
      for (const r of routes) {
        if (r.method !== method) continue;
        const params = matchRoute(r.pattern, path);
        if (params) return { handler: r.handler, params };
      }
      return null;
    },
  };
}

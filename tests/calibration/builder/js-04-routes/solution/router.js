// A tiny router: literal segments and :name parameters.

export function matchRoute(pattern, path) {
  const want = pattern.split('/');
  const got = path.split('/');
  if (want.length !== got.length) return null;
  const params = {};
  for (let i = 0; i < want.length; i++) {
    if (want[i].startsWith(':')) {
      if (got[i] === '') return null;
      params[want[i].slice(1)] = decodeURIComponent(got[i]);
    } else if (want[i] !== got[i]) {
      return null;
    }
  }
  return params;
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

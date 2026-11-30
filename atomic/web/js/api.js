// Server calls. Errors come back as {error} JSON; they are thrown as Error with that message.

async function req(method, url, body) {
  const opts = { method, headers: {} };
  if (body !== undefined) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  let r;
  try {
    r = await fetch(url, opts);
  } catch {
    throw new Error("Cannot reach the Atomic server. Is it running?");
  }
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error || `The server answered ${r.status}.`);
  return data;
}

export const api = {
  get: (u) => req("GET", u),
  post: (u, b = {}) => req("POST", u, b),
  put: (u, b = {}) => req("PUT", u, b),
  patch: (u, b = {}) => req("PATCH", u, b),
  del: (u, b) => req("DELETE", u, b),
};

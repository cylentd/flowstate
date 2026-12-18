# Live APIs and websites: one request at a time (moved out of shared/instructions.md on 2026-12-02 to cut per-session startup tokens)

Every request to a third-party site or API leaves this home IP, and rate limits are counted per IP, not per session. A burst of exploratory probes looks identical to abuse and gets the IP blocked for every tool on the machine, including the production poller the probe was meant to help. This happened on 2026-09-06: a dozen Target search calls in one minute earned a 403 captcha on every Target endpoint for over twenty minutes.

- One request per host at a time, and read the answer before sending the next. No parallel probes against the same host, no loops over keywords or IDs to "see what comes back".
- Batch where the API allows (multi-ID parameters) and cache what was fetched in the scratchpad. Re-read the file, don't re-hit the host.
- A 403, 429, or captcha means stop hitting that host for at least 15 minutes and say so. Don't retry, don't switch to a sibling endpoint on the same host.
- Prefer an official API with a key over a reverse-engineered one. Published limits beat guessed ones.
- Never run exploration against a host while a production poller is also hitting it. The poller pays for the probe's mistakes.

### Discover the schema before guessing at requests

Trial-and-error against a live API burns requests you were told to ration, and each failed guess looks like the last one, so read before you probe:

- Look for a schema before writing any request: `/openapi.json`, `/swagger.json`, `/.well-known/openapi`, a GraphQL introspection query, or an `OPTIONS` request. One call can return the whole shape instead of ten guesses at it.
- If a browser already loaded the target page, its network log has the real request: real headers, real auth, real query params. Read that before hand-rolling one. A CORS preflight (`OPTIONS` before the real call) is itself a signal the client sent a non-simple header, e.g. an API key — worth noticing, not skipping past.
- Fetch one record and print its actual shape before writing a parser against assumed field names.
- Prefer `ETag`/`If-None-Match` or `If-Modified-Since` on a repeated fetch of the same resource so an unchanged poll costs a `304`, not a full body.

### Diagnose from the response, not from the symptom

A parse error downstream of a bad response is not the same fact as the response itself, and naming the wrong cause sends the next fix in the wrong direction:

- On any non-2xx, read the response body before concluding why. `401`/`403` means an auth problem, not volume. `429` (check for `Retry-After`) means volume. Don't infer rate-limiting from a `TypeError` several lines downstream of the real failure.
- A key or token found in a public JS bundle or page source is not yours to use. It authenticates as the site's own client, against the site's own quota. Using it is a standing decision, not a technical detail — name it to the user and let them decide, never wire it into a scheduled job silently.
- The IETF `RateLimit`/`RateLimit-Policy` header fields (`draft-ietf-httpapi-ratelimit-headers`) are still a draft, not an RFC — read them opportunistically when present, never depend on them being there.

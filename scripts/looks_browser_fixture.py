"""Offline Chromium pages. Only explicitly fulfilled resources at FIXTURE_ORIGIN are available."""
from contextlib import contextmanager
from functools import partial
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import urlsplit


# Virtual fixture origin. No service is started or contacted on this port.
FIXTURE_ORIGIN = "http://127.0.0.1:18080"


def fixture_url(url):
    parsed = urlsplit(url)
    if (parsed.scheme, parsed.netloc) != ("http", urlsplit(FIXTURE_ORIGIN).netloc):
        raise ValueError("URL must use the explicit loopback fixture origin")
    return url


def launch_fixture_browser(playwright):
    # Disable name resolution as a browser-level backstop for background network traffic.
    return playwright.chromium.launch(args=["--host-resolver-rules=MAP * ~NOTFOUND",
                                            "--disable-background-networking"])


@contextmanager
def fixture_page(browser, **options):
    context = browser.new_context(**options, offline=True, service_workers="block")
    try:
        context.route("**/*", lambda route: route.abort("blockedbyclient"))
        context.route_web_socket("**/*", lambda ws: ws.close())
        yield context.new_page()
    finally:
        context.close()


def serve_assets(page, base):
    base = fixture_url(base)
    def serve(path, route):
        route.fulfill(path=path)

    for asset in Path(__file__).with_name("flowstate_page").iterdir():
        if asset.suffix in {".html", ".js", ".css"} or asset.name in {"ribbon.webp", "ribbon.webm"}:
            asset_url = base + asset.name
            page.route(lambda url, expected=asset_url: url.partition("?")[0] == expected,
                       partial(serve, asset))


@contextmanager
def denied_sink():
    hits = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append(self.path)
            self.send_error(HTTPStatus.NOT_FOUND)

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", hits
        finally:
            server.shutdown()
            thread.join()


def verify_denied_sink(page):
    """Exercise the caller's own page/context. A second loopback port represents a forbidden origin."""
    with denied_sink() as (sink, hits):
        redirect = FIXTURE_ORIGIN + "/probe-redirect"
        destination = sink + "/redirected"
        requested = set()
        redirects = []
        page.on("request", lambda request: requested.add(request.url))
        def record_redirect(response):
            if response.url == redirect:
                redirects.append((response.status, response.headers.get("location")))

        page.on("response", record_redirect)
        page.route(redirect, lambda route: route.fulfill(
            status=HTTPStatus.FOUND, headers={"Location": destination}))
        outcome = page.evaluate("""async ([sink, redirect]) => {
          const fetchDenied = url => fetch(url, {mode:'no-cors'}).then(() => false, () => true);
          const mediaDenied = tag => new Promise(resolve => {
            const element = document.createElement(tag);
            element.onerror = () => resolve(true);
            element.onloadeddata = () => resolve(false);
            element.preload = 'auto'; element.src = sink + '/' + tag; element.load();
          });
          return Promise.all([fetchDenied(sink + '/fetch'), mediaDenied('video'),
                              mediaDenied('audio'), fetchDenied(redirect)]);
        }""", [sink, redirect])
        assert outcome == [True, True, True, True]
        assert {sink + "/fetch", sink + "/video", sink + "/audio", redirect} <= requested
        assert redirects == [(HTTPStatus.FOUND, destination)]
        assert hits == []
        print("Denied fixture sink requests:", len(hits))

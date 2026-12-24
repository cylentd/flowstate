"""The Vercel and Cloudflare calls a launch needs. Field names checked against both services' docs on 2026-12-23."""
import hashlib
import http.client
import json
import urllib.error
import urllib.request
from urllib.parse import quote, urlencode

from launch_rules import Stop

VERCEL = "https://api.vercel.com"
CLOUDFLARE = "https://api.cloudflare.com/client/v4"
AGENT = "launch-game/1"
TIMEOUT_S = 60
FIRST_ERROR = 400
NOT_FOUND = 404
PAGE_SIZE = 100  # Vercel's largest page of domains
AUTOMATIC_TTL = 1  # Cloudflare's value for "automatic"


def send(method, url, headers, body):
    """One request, as (status, bytes). An HTTP error is an answer; no connection raises OSError."""
    request = urllib.request.Request(url, data=body, method=method, headers={"User-Agent": AGENT, **headers})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_S) as reply:
            return reply.status, reply.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()
    except http.client.HTTPException as error:
        raise OSError(f"the connection broke: {type(error).__name__}") from error


class Service:
    def __init__(self, base, token, transport):
        self.base, self.token, self.transport = base, token, transport

    def call(self, method, path, body=None, query=None, headers=None):
        """The decoded answer, or None for a 404. Any other refusal stops with the service's own words."""
        url = f"{self.base}{path}" + (f"?{urlencode(query)}" if query else "")
        sent = {"Authorization": f"Bearer {self.token}", "Content-Type": "application/json", **(headers or {})}
        raw = body if isinstance(body, bytes) or body is None else json.dumps(body).encode()
        status, answer = self.transport(method, url, sent, raw)
        if status == NOT_FOUND:
            return None
        if status >= FIRST_ERROR:
            raise Stop(f"{method} {path} was refused ({status}): {reason(answer)}")
        try:
            return json.loads(answer or b"{}")
        except ValueError as error:
            raise Stop(f"{method} {path} gave an answer that is not JSON") from error

    def need(self, method, path, **rest):
        answer = self.call(method, path, **rest)
        if answer is None:
            raise Stop(f"{method} {path} was refused ({NOT_FOUND}): not found")
        return answer


def reason(answer):
    try:
        data = json.loads(answer)
        problems = data.get("errors") or [data["error"]]
        return "; ".join(str(problem["message"]) for problem in problems)
    except (ValueError, KeyError, TypeError, AttributeError):
        return "no reason given"


class Vercel(Service):
    def __init__(self, token, team, transport=send):
        super().__init__(VERCEL, token, transport)
        self.team = {"teamId": team} if team else {}

    def check(self):
        self.need("GET", "/v9/projects", query={**self.team, "limit": 1})

    def project(self, name):
        return self.call("GET", f"/v9/projects/{quote(name)}", query=self.team)

    def create_project(self, name):
        body = {"name": name, "framework": None, "outputDirectory": "."}
        return self.need("POST", "/v11/projects", body=body, query=self.team)

    def hosts(self, project_id):
        """The project's addresses, as {address: whether Vercel accepts that the team owns it}."""
        query = {**self.team, "limit": PAGE_SIZE}
        answer = self.need("GET", f"/v9/projects/{project_id}/domains", query=query)
        return {row["name"]: row["verified"] for row in answer["domains"]}

    def owner(self, host):
        """The project that serves this address now, or None."""
        alias = self.call("GET", f"/v4/aliases/{quote(host)}", query=self.team)
        return self.project(alias["projectId"]) if alias else None

    def upload(self, data):
        digest = hashlib.sha1(data).hexdigest()
        headers = {"Content-Type": "application/octet-stream", "x-vercel-digest": digest}
        self.need("POST", "/v2/files", body=data, query=self.team, headers=headers)
        return {"sha": digest, "size": len(data)}

    def deploy(self, project, files):
        body = {"name": project["name"], "project": project["id"], "target": "production", "files": files,
                "projectSettings": {"framework": None, "outputDirectory": "."}}
        query = {**self.team, "skipAutoDetectionConfirmation": 1}
        return self.need("POST", "/v13/deployments", body=body, query=query)["id"]

    def deployment(self, deployment_id):
        return self.need("GET", f"/v13/deployments/{deployment_id}", query=self.team)

    def add_host(self, project_id, host):
        return self.need("POST", f"/v10/projects/{project_id}/domains", body={"name": host}, query=self.team)

    def host_config(self, host, project_id):
        query = {**self.team, "projectIdOrName": project_id}
        return self.need("GET", f"/v6/domains/{quote(host)}/config", query=query)


class Cloudflare(Service):
    def __init__(self, token, domain, zone=None, transport=send):
        super().__init__(CLOUDFLARE, token, transport)
        self.domain, self._zone = domain, zone

    @property
    def zone(self):
        if not self._zone:
            self._zone = self._look_up_zone()
        return self._zone

    def _look_up_zone(self):
        why = "it lists no such domain"
        try:
            found = self.need("GET", "/zones", query={"name": self.domain})["result"]
            if found:
                return found[0]["id"]
        except Stop as refusal:
            why = str(refusal)
        raise Stop(f"the Cloudflare key cannot look up {self.domain} ({why}). If the key is right, set "
                   "launch.cloudflare_zone in ~/.flowstate/config.json to the Zone ID on the domain's Overview page")

    def records(self, host):
        return self.need("GET", f"/zones/{self.zone}/dns_records", query={"name.exact": host})["result"]

    def check(self):
        self.records(self.domain)

    def add_record(self, host, target):
        body = {"type": "CNAME", "name": host, "content": target, "proxied": False, "ttl": AUTOMATIC_TTL,
                "comment": "added by the launch-game skill"}
        self.need("POST", f"/zones/{self.zone}/dns_records", body=body)

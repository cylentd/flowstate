"""An in-memory Vercel, Cloudflare and public web for the launch tests. No request leaves the process."""
import hashlib
import json
from urllib.parse import parse_qs, unquote, urlsplit

TARGET = "abc123.vercel-dns-017.com"
ZONE = "zone1"
TEAM = "team_1"
KEYS = {"api.vercel.com": "Bearer v-secret", "api.cloudflare.com": "Bearer c-secret"}
DENIED = 403, {"errors": [{"message": "Not authorized"}]}


class FakeCloud:
    """Answers `send(method, url, headers, body)` the way the two services document it."""

    def __init__(self):
        self.projects = {}
        self.records = []
        self.uploads = {}
        self.site = {}
        self.calls = []
        self.deploy_state = "READY"
        self.verified = True
        self.dns_blind = False
        self.stale_page_reads = 0
        self.zones = 200, {"success": True, "result": [{"id": ZONE}]}
        self.stale_files = {}

    def add_project(self, name, hosts=(), link=None):
        self.projects[name] = {"id": f"prj_{name}", "name": name, "hosts": list(hosts), "link": link}

    def add_record(self, host, content=TARGET, kind="CNAME", proxied=False):
        self.records.append({"name": host, "type": kind, "content": content, "proxied": proxied})

    def writes(self):
        return [(method, path) for method, path in self.calls if method != "GET"]

    def send(self, method, url, headers, body):
        parts = urlsplit(url)
        self.calls.append((method, parts.path))
        if parts.netloc in KEYS and headers.get("Authorization") != KEYS[parts.netloc]:
            return self._reply(DENIED)
        if parts.netloc == "api.vercel.com":
            if parse_qs(parts.query).get("teamId") != [TEAM]:
                return self._reply(DENIED)
            return self._reply(self._vercel(method, parts.path, headers, body))
        if parts.netloc == "api.cloudflare.com":
            return self._reply(self._cloudflare(method, parts, body))
        return self._page(parts.netloc, unquote(parts.path))

    @staticmethod
    def _reply(answer):
        status, data = answer
        return status, json.dumps(data).encode()

    def _page(self, host, path):
        if self.stale_page_reads:
            self.stale_page_reads -= 1
            raise OSError("name not found yet")
        resolves = any(row["name"] == host for row in self.records)
        name = path.lstrip("/") or "index.html"
        if self.stale_files.get(name):
            self.stale_files[name] -= 1
            return 200, b"old"
        served = self.site.get(host, {}) if resolves else {}
        return (200, served[name]) if name in served else (404, b"")

    def _find(self, key):
        return next((p for p in self.projects.values() if key in (p["name"], p["id"])), None)

    @staticmethod
    def _public(project):
        return {key: project[key] for key in ("id", "name", "link")}

    def _vercel(self, method, path, headers, body):
        if path == "/v2/files":
            self.uploads[headers["x-vercel-digest"]] = body
            return 200, {"urls": []}
        data = json.loads(body) if body else {}
        if path == "/v13/deployments":
            return self._deploy(data)
        if path.startswith("/v13/deployments/"):
            return 200, {"readyState": self.deploy_state, "readySubstate": "PROMOTED", "errorMessage": "boom"}
        if path.startswith("/v4/aliases/"):
            return self._alias(unquote(path.split("/")[3]))
        if path.startswith("/v6/domains/"):
            return self._domain_config(unquote(path.split("/")[3]))
        return self._project(method, path, data)

    def _deploy(self, data):
        project = self._find(data["project"])
        project["deployment"] = data
        project["served"] = {row["file"]: self.uploads[row["sha"]] for row in data["files"]}
        for host in project["hosts"]:
            self.site[host] = project["served"]
        return 200, {"id": "dpl_1", "url": "x.vercel.app"}

    def _alias(self, host):
        owner = next((p for p in self.projects.values() if host in p["hosts"]), None)
        return (200, {"alias": host, "projectId": owner["id"]}) if owner else (404, {})

    def _domain_config(self, host):
        points_here = any(row["name"] == host and row["content"] == TARGET for row in self.records)
        choices = [{"rank": 2, "value": "cname.vercel-dns.com."}, {"rank": 1, "value": f"{TARGET}."}]
        return 200, {"misconfigured": self.dns_blind or not points_here, "recommendedCNAME": choices}

    def _project(self, method, path, data):
        if (method, path) == ("POST", "/v11/projects"):
            self.add_project(data["name"])
            return 200, self._public(self.projects[data["name"]])
        if path == "/v9/projects":
            return 200, {"projects": []}
        project = self._find(path.split("/")[3])
        if project is None:
            return 404, {"error": {"code": "not_found", "message": "Project not found"}}
        if not path.endswith("/domains"):
            return 200, self._public(project)
        if method == "POST":
            return self._add_domain(project, data["name"])
        return 200, {"domains": [{"name": host, "verified": self.verified} for host in project["hosts"]]}

    def _add_domain(self, project, host):
        if any(host in other["hosts"] for other in self.projects.values()):
            return 409, {"error": {"code": "domain_taken", "message": "already assigned to another project"}}
        project["hosts"].append(host)
        self.site[host] = project["served"]
        return 200, {"name": host, "verified": self.verified, "verification": []}

    def _cloudflare(self, method, parts, body):
        if parts.path.endswith("/zones"):
            return self.zones
        if method == "POST":
            self.records.append(json.loads(body))
            return 200, {"success": True, "result": self.records[-1]}
        wanted = parse_qs(parts.query).get("name.exact", [None])[0]
        return 200, {"success": True, "result": [r for r in self.records if wanted in (None, r["name"])]}


def sha1(data):
    return hashlib.sha1(data).hexdigest()

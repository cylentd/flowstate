"""Put a built static game on Vercel at <name>.<your domain>, with its DNS record in Cloudflare.

launch.py plan FOLDER NAME [--project P]   read everything, change nothing, say what `go` would do
launch.py go FOLDER NAME [--project P]     do it, then prove the public page is this build
              --update                     needed to replace what is already live there
launch.py save-key vercel|cloudflare FILE  check an API key and store it in ~/.flowstate/secrets

Settings are under "launch" in ~/.flowstate/config.json: domain, vercel_team, cloudflare_zone (optional).
"""
import argparse
from dataclasses import dataclass
import json
from pathlib import Path
import sys
import time
from urllib.parse import quote

import launch_api
from launch_api import Cloudflare, Vercel
from launch_rules import (Stop, clean_key, cname_target, game_files, host_for, loaded_files, needs_record,
                          others_served, refuse_proxied)

POLL_S = 5
DEPLOY_TRIES = 120  # 10 minutes
DNS_TRIES = 120  # 10 minutes: a new record is usually seen within one
PAGE_TRIES = 120  # 10 minutes: covers the first certificate
OWNER_ONLY = 0o600
OK = 200
FAILED = {"ERROR", "CANCELED", "BLOCKED"}
UNVERIFIED = ("Vercel wants proof that you own {host}: verify it on the project's Domains page, "
              "then run it again with --update")


@dataclass
class Plan:
    host: str
    name: str
    files: dict
    project: dict | None
    attached: bool
    others: list

    def lines(self):
        size = sum(path.stat().st_size for path in self.files.values())
        hosts = " and ".join([self.host, *self.others])
        yield f"REPLACES what is live at https://{hosts}" if self.attached else f"Address:  https://{self.host}"
        yield f"Files:    {len(self.files)} ({size:,} bytes), all public"
        yield f"Vercel:   {'new version of project' if self.project else 'new Vercel project'} '{self.name}'"
        yield "DNS:      kept, or added if missing" if self.attached else "DNS:      new CNAME in Cloudflare, DNS only"

    def again(self, attached):
        """What to add to the command after a stop part way through."""
        return f"run it again with --project {self.name}" + (" --update" if attached else "")


class Launcher:
    def __init__(self, vercel, cloudflare, transport, sleep):
        self.vercel, self.cloudflare = vercel, cloudflare
        self.transport, self.sleep = transport, sleep

    def plan(self, folder, name, project_name):
        host = host_for(name, self.cloudflare.domain)
        files = game_files(folder)
        project = self.vercel.project(project_name or name)
        if project_name and project is None:
            raise Stop(f"there is no Vercel project '{project_name}': check the name, or drop --project for a new one")
        hosts = self._hosts(project)
        attached, others = host in hosts, others_served(hosts, host)
        if attached:
            self._check_live(project, host, verified=hosts[host])
        else:
            self._check_new(project, host, others, named=bool(project_name))
        return Plan(host, project_name or name, files, project, attached, others)

    def _hosts(self, project):
        if project is None:
            return {}
        if project.get("link"):
            raise Stop(f"project '{project['name']}' deploys from Git: push to its repo to update it")
        return self.vercel.hosts(project["id"])

    def _check_live(self, project, host, verified):
        if not verified:
            raise Stop(UNVERIFIED.format(host=host))
        self._record_needed(project["id"], host)

    def _check_new(self, project, host, others, named):
        owner = self.vercel.owner(host)
        if owner:
            raise Stop(f"{host} is served by another Vercel project, '{owner['name']}': "
                       f"if that is this game, add --project {owner['name']}")
        if others:
            raise Stop(f"project '{project['name']}' already serves {', '.join(others)}: use a project of its own")
        if project and not named:
            raise Stop(f"a Vercel project '{project['name']}' exists but does not serve {host}: "
                       f"if it is this game, add --project {project['name']}")
        records = self.cloudflare.records(host)
        if records:
            raise Stop(f"{host} already points to {records[0]['content']}: pick another name")

    def _record_needed(self, project_id, host):
        """The CNAME target to add, or None when DNS is right. Stops when the record is somebody else's."""
        records = self.cloudflare.records(host)
        refuse_proxied(records, host)
        config = self.vercel.host_config(host, project_id)
        if not config["misconfigured"]:
            return None
        target = cname_target(config)
        return target if needs_record(records, host, target) else None

    def go(self, plan, update):
        if plan.attached and not update:
            raise Stop(f"{plan.host} is already live: if this is a new version of that same game, add --update")
        if update and not plan.attached:
            raise Stop(f"{plan.host} is not live, so there is nothing to update: check the name, or drop --update")
        project = plan.project or self.vercel.create_project(plan.name)
        files = [{"file": name, **self.vercel.upload(path.read_bytes())} for name, path in plan.files.items()]
        self._wait_for_deploy(self.vercel.deploy(project, files), plan)
        if not plan.attached and not self.vercel.add_host(project["id"], plan.host)["verified"]:
            raise Stop(UNVERIFIED.format(host=plan.host))
        self._point_dns(project["id"], plan)
        page = plan.files["index.html"].read_bytes()
        self._wait_for_file(plan.host, "", page)
        for name in loaded_files(page.decode("utf-8", errors="replace"), plan.files):
            self._wait_for_file(plan.host, name, plan.files[name].read_bytes())

    def _wait_for_deploy(self, deployment_id, plan):
        for _ in range(DEPLOY_TRIES):
            state = self.vercel.deployment(deployment_id)
            if state["readyState"] in FAILED:
                raise Stop(f"Vercel could not deploy it: {state.get('errorMessage') or state['readyState']}")
            if state["readyState"] == "READY" and state.get("readySubstate", "PROMOTED") == "PROMOTED":
                return
            self.sleep(POLL_S)
        now = "/".join(filter(None, (state["readyState"], state.get("readySubstate"))))
        raise Stop(f"Vercel has not put it in production yet ({now}): wait, then {plan.again(plan.attached)}")

    def _point_dns(self, project_id, plan):
        target = self._record_needed(project_id, plan.host)
        if target:
            self.cloudflare.add_record(plan.host, target)
        for _ in range(DNS_TRIES):
            if not self.vercel.host_config(plan.host, project_id)["misconfigured"]:
                return
            self.sleep(POLL_S)
        raise Stop(f"Vercel does not see the DNS record for {plan.host} yet: wait, then {plan.again(attached=True)}")

    def _wait_for_file(self, host, name, expected):
        url, seen = f"https://{host}/{quote(name)}", "no answer"
        for _ in range(PAGE_TRIES):
            try:
                status, body = self.transport("GET", url, {"Cache-Control": "no-cache"}, None)
                if status == OK and body == expected:
                    return
                seen = f"status {status}, not this build's file"
            except OSError as error:
                seen = str(error)
            self.sleep(POLL_S)
        raise Stop(f"everything is set up, but {url} does not show this build yet ({seen})")


def settings(home):
    path = home / ".flowstate" / "config.json"
    found = json.loads(path.read_text(encoding="utf-8-sig")).get("launch", {}) if path.exists() else {}
    if not found.get("domain"):
        raise Stop(f"set launch.domain in {path}, for example \"launch\": {{\"domain\": \"example.com\"}}")
    return found


def key_path(home, service):
    return home / ".flowstate" / "secrets" / f"{service}-token"


def read_key(home, service):
    path = key_path(home, service)
    if not path.exists():
        raise Stop(f"no {service} key yet: run launch.py save-key {service} FILE")
    return clean_key(path.read_bytes(), path)


def connect(service, key, conf, transport):
    if service == "vercel":
        return Vercel(key, conf.get("vercel_team"), transport)
    return Cloudflare(key, conf["domain"], conf.get("cloudflare_zone"), transport)


def save_key(home, service, source, transport):
    key = clean_key(source.read_bytes(), source)
    connect(service, key, settings(home), transport).check()
    path = key_path(home, service)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch(mode=OWNER_ONLY)
    path.write_text(key, encoding="utf-8")
    print(f"The {service} key works and is stored in {path}")


def launch(args, home, transport, sleep):
    conf = settings(home)
    services = [connect(name, read_key(home, name), conf, transport) for name in ("vercel", "cloudflare")]
    launcher = Launcher(*services, transport, sleep)
    plan = launcher.plan(args.folder, args.name, args.project)
    print("\n".join(plan.lines()), flush=True)
    if args.command == "go":
        launcher.go(plan, args.update)
        print(f"LIVE https://{plan.host}")


def parse(argv):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("plan", "go"):
        sub = commands.add_parser(command)
        sub.add_argument("folder", type=Path)
        sub.add_argument("name")
        sub.add_argument("--project")
        sub.add_argument("--update", action="store_true")
    key = commands.add_parser("save-key")
    key.add_argument("service", choices=("vercel", "cloudflare"))
    key.add_argument("file", type=Path)
    return parser.parse_args(argv)


def main(argv=None, home=None, send=launch_api.send, sleep=time.sleep):
    args = parse(argv)
    home = home or Path.home()
    try:
        if args.command == "save-key":
            save_key(home, args.service, args.file, send)
        else:
            launch(args, home, send, sleep)
    except (Stop, OSError) as problem:
        print(f"STOPPED: {problem}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

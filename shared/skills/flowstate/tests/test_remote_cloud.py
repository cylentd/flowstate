"""#2235: nonvisual builds and reviews go to a Claude cloud run first."""
import json
import subprocess
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from _fresh_helpers import FLOWSTATE, run, sandbox_env, write_brief
from test_live_lead_delivery import SCRIPT, ledger_file, receipt, seed
from test_worker_fleet import SCHEMA, write_config

PC = "env-pc"
CLOUD_ID = "cloud-env-test"
POOL = [{"id": PC, "cap": 1, "local": True}]
CONFIG = {"worker_environments": POOL, "cloud_environment_id": CLOUD_ID}
BUILD = ("--cloud-eligible", "build")
REVIEW = ("--cloud-eligible", "review", "--builder", "codex")
MODEL = "claude-sonnet-5-6"


def git(folder, *args):
    done = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=folder,
                          env=sandbox_env(folder), check=True, capture_output=True, text=True)
    return done.stdout.strip()


def commit(folder, name, text, message):
    target = folder / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    git(folder, "add", name)
    git(folder, "commit", "-q", "-m", message)


@pytest.fixture
def repos(tmp_path):
    """A bare origin, the PC checkout and the clone a cloud run works in."""
    origin, pc, run_clone = (tmp_path / name for name in ("origin.git", "pc", "run"))
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin))
    git(tmp_path, "clone", "-q", str(origin), str(pc))
    commit(pc, "app.txt", "base", "base")
    git(pc, "push", "-q", "origin", "HEAD:main")
    git(tmp_path, "clone", "-q", str(origin), str(run_clone))
    return SimpleNamespace(origin=origin, pc=pc, run=run_clone, tmp=tmp_path, base=git(pc, "rev-parse", "HEAD"))


@pytest.fixture
def world(repos):
    """The repos plus a home whose one-slot machine pool is full."""
    repos.home = repos.tmp / "home"
    repos.home.mkdir()
    write_config(repos.home, CONFIG)
    repos.cli = lambda *args: run([SCRIPT, *args], sandbox_env(repos.home), repos.pc)
    seed(repos.cli, attempts={"busy": row()})
    return repos


def row(**fields):
    base = {"task": "t", "stage": "build", "expected": {"repo": "r", "scope": "other"}, "outcome": "open",
            "observed": None, "started": datetime.now(timezone.utc).isoformat()}
    return {**base, **fields}


def cloud_row(**fields):
    assignment = {"environment": "cloud", "expires": "2999-01-01T00:00:00Z"}
    return row(remote={"assignment": assignment, "cloud": {"branch": "claude/x"}}, **fields)


def add_rows(world, **attempts):
    data = json.loads(ledger_file(world.cli).read_text(encoding="utf-8"))
    data["attempts"].update(attempts)
    seed(world.cli, **data)


def start(world, attempt="c1", stage="build", model=MODEL, provider="claude"):
    done = world.cli("attempt-start", attempt, "--task", attempt, "--stage", stage, "--provider", provider,
                     "--model", model, "--checkout", ".", "--scope", "app", "--remote-environment", "cloud",
                     "--brief", write_brief(world.tmp, attempt))
    assert done.returncode == 0, done.stderr


def create(world, attempt="c1", *flags):
    brief = world.tmp / "task.md"
    brief.write_text("Add the greeting.\n", encoding="utf-8")
    return world.cli("cloud-create", attempt, "--brief", brief, *flags)


def push_run(world, files, message="Add greeting\n\ntests 3 passed", attempt="c1"):
    git(world.run, "switch", "-q", "-c", f"claude/{attempt}", world.base)
    for name, text in files.items():
        commit(world.run, name, text, message)
    git(world.run, "push", "-q", "origin", f"claude/{attempt}")
    return git(world.run, "rev-parse", "HEAD")


@pytest.fixture
def created(world):
    start(world)
    done = create(world)
    assert done.returncode == 0, done.stderr
    world.body = json.loads(done.stdout)
    return world


def without_gemini(world):
    """Gemini leads the tracked review rank, so a review names Claude only while it is out."""
    assert world.cli("plan-set", "gemini", "out").returncode == 0


def select(world, *flags):
    done = world.cli("select-worker-host", *flags, "--json")
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


@pytest.mark.parametrize("flags", [BUILD, REVIEW, (*BUILD, "--os", "linux")], ids=["build", "review", "linux"])
def test_a_full_fleet_sends_eligible_work_to_the_cloud(world, flags):
    without_gemini(world)
    assert select(world, *flags) == {"target": "cloud", "selected": "cloud", "label": "cloud",
                                     "reason": "fleet-full"}


def test_a_review_another_vendor_can_take_stays_queued(world):
    assert select(world, *REVIEW)["cloud"] == "route review --builder codex does not name Claude"


def test_a_build_is_offered_to_the_cloud_while_gemini_leads_the_build_route(world):
    assert world.cli("routing-set", "plans").returncode == 0
    seed(world.cli, attempts={})
    assert world.cli("route", "build").stdout.splitlines()[0] == "antigravity/gemini-4-neon"
    assert select(world, *BUILD)["target"] == "cloud"


@pytest.mark.parametrize(("builder", "gemini", "target"), [
    ("codex", "ok", "queue"), ("codex", "low", "queue"), ("codex", "out", "cloud"), ("antigravity", "ok", "cloud"),
], ids=["gemini-ok", "gemini-low", "gemini-out", "gemini-built"])
def test_a_review_is_offered_to_the_cloud_only_while_gemini_cannot_take_it(world, builder, gemini, target):
    assert world.cli("plan-set", "gemini", gemini).returncode == 0
    assert select(world, "--cloud-eligible", "review", "--builder", builder)["target"] == target


def test_without_the_flag_a_full_fleet_still_queues(world):
    assert select(world) == {"target": "queue", "selected": None, "label": "queue", "reason": "no-room",
                             "reasons": {"env-pc": ["at-cap"]}}


@pytest.mark.parametrize("flags", [BUILD, REVIEW], ids=["build", "review"])
def test_the_cloud_wins_over_a_machine_with_room(world, flags):
    without_gemini(world)
    seed(world.cli, attempts={})
    assert select(world, *flags) == {"target": "cloud", "selected": "cloud", "label": "cloud",
                                     "reason": "cloud-first"}


def readings(world, **cpu_by_machine):
    """A reads file; a CPU of None is a reading that carries no CPU figure."""
    rows = [{"environmentId": name.replace("_", "-"), "machine": {} if cpu is None else {"cpuUsedPercent": cpu}}
            for name, cpu in cpu_by_machine.items()]
    target = world.tmp / "reads.json"
    target.write_text(json.dumps(rows), encoding="utf-8")
    return "--reads-json", target


@pytest.fixture
def on_credits(world):
    """A free pool and a user routing file where the credits plan leads `route build`."""
    seed(world.cli, attempts={})
    routing = json.loads((FLOWSTATE.parents[1] / "routing.json").read_text(encoding="utf-8"))
    plans = routing["modes"]["plans"]
    plans["plans"]["claude-credits"] = {"instances": ["claudeCredits"]}
    plans["jobs"]["build"].insert(0, [f"claudeCredits/{MODEL}"])
    (world.home / ".flowstate" / "routing.json").write_text(json.dumps(routing), encoding="utf-8")
    return world


def test_a_build_on_credits_takes_a_machine_under_half_cpu(on_credits):
    assert select(on_credits, *BUILD, *readings(on_credits, env_pc=49))["target"] == "local"


@pytest.mark.parametrize("cpu", [50, None], ids=["half", "unread"])
def test_a_build_on_credits_skips_a_machine_not_known_to_be_idle(on_credits, cpu):
    assert select(on_credits, *BUILD, *readings(on_credits, env_pc=cpu))["target"] == "cloud"


def test_a_build_on_credits_with_no_readings_goes_to_the_cloud(on_credits):
    assert select(on_credits, *BUILD)["target"] == "cloud"


def test_a_build_on_credits_chooses_only_among_idle_machines(on_credits):
    write_config(on_credits.home, {**CONFIG, "worker_environments": [*POOL, {"id": "env-b", "cap": 1, "priority": 1}]})
    choice = select(on_credits, *BUILD, *readings(on_credits, env_pc=60, env_b=10))
    assert (choice["target"], choice["selected"]) == ("remote", "env-b")


def test_a_review_goes_to_the_cloud_while_builds_run_on_credits(on_credits):
    without_gemini(on_credits)
    assert select(on_credits, *REVIEW, *readings(on_credits, env_pc=10))["target"] == "cloud"


@pytest.mark.parametrize("state", ["low", "out"])
def test_a_build_goes_to_the_cloud_once_the_credits_plan_is_not_ok(on_credits, state):
    assert on_credits.cli("plan-set", "claude-credits", state).returncode == 0
    assert select(on_credits, *BUILD, *readings(on_credits, env_pc=10))["target"] == "cloud"


@pytest.mark.parametrize(("flags", "state", "why"), [
    (BUILD, "low", "the claude plan is low"),
    ((*BUILD, "--os", "linux", "--tag", "gpu"), "ok", "needs a particular machine"),
], ids=["limit", "particular"])
def test_a_refused_cloud_keeps_the_machine_answer_and_says_why(world, flags, state, why):
    seed(world.cli, attempts={})
    write_config(world.home, {**CONFIG, "worker_environments": [{**POOL[0], "os": "linux", "tags": ["gpu"]}]})
    assert world.cli("plan-set", "claude", state).returncode == 0
    choice = select(world, *flags)
    assert (choice["target"], why in choice["cloud"]) == ("local", True)


@pytest.mark.parametrize(("flags", "config", "why"), [
    (BUILD, {"worker_environments": POOL}, "cloud_environment_id is not set"),
    (BUILD, {**CONFIG, "worker_routing_mode": "reserve"}, "reserve routing"),
    ((*BUILD, "--os", "darwin"), CONFIG, "needs a particular machine"),
    ((*BUILD, "--tag", "ios-sim"), CONFIG, "needs a particular machine"),
    (("--cloud-eligible", "review"), CONFIG, "needs --builder"),
    (("--cloud-eligible", "review", "--builder", "claude"), CONFIG, "does not name Claude"),
], ids=["no-environment", "reserve", "os", "tag", "no-builder", "claude-built"])
def test_a_limit_keeps_the_job_queued(world, flags, config, why):
    write_config(world.home, config)
    choice = select(world, *flags)
    assert choice["target"] == "queue"
    assert why in choice["cloud"]


@pytest.mark.parametrize("state", ["low", "out"])
def test_claude_must_be_ok(world, state):
    assert world.cli("plan-set", "claude", state).returncode == 0
    choice = select(world, *BUILD)
    assert (choice["target"], choice["cloud"]) == ("queue", f"the claude plan is {state}")


def test_a_hand_set_ok_claude_plan_is_enough(world):
    assert world.cli("plan-set", "claude", "ok").returncode == 0
    assert select(world, *BUILD)["target"] == "cloud"


@pytest.mark.parametrize(("open_runs", "target"), [(7, "cloud"), (8, "queue")])
def test_at_most_eight_cloud_runs_are_open_at_once(world, open_runs, target):
    add_rows(world, **{f"run{n}": cloud_row() for n in range(open_runs)})
    assert select(world, *BUILD)["target"] == target


def test_finished_cloud_runs_do_not_count(world):
    # 7 open runs is one below the limit, so a finished run that counted would queue the build.
    add_rows(world, closed=cloud_row(outcome="accepted"), delivered=cloud_row(delivered="2026-01-01T00:00:00Z"),
             old=cloud_row(started=(datetime.now(timezone.utc) - timedelta(days=2)).isoformat()),
             **{f"run{n}": cloud_row() for n in range(7)})
    assert select(world, *BUILD)["target"] == "cloud"


def test_create_prints_the_remote_trigger_body(created):
    ccr = created.body["job_config"]["ccr"]
    assert (created.body["enabled"], created.body["clear_mcp_connections"]) == (True, True)
    assert ccr["environment_id"] == CLOUD_ID
    assert ccr["session_context"]["model"] == MODEL
    assert ccr["session_context"]["sources"] == [{"git_repository": {"url": str(created.origin)}}]


def test_the_run_starts_a_few_minutes_ahead_in_utc(created):
    due = datetime.strptime(created.body["run_once_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    assert timedelta() < due - datetime.now(timezone.utc) < timedelta(minutes=10)


def test_the_build_prompt_carries_the_brief_and_the_rules(created):
    message = created.body["job_config"]["ccr"]["events"][0]["data"]["message"]
    assert message["role"] == "user"
    for text in ("Add the greeting.", "claude/c1", created.base, "Start no subagents", "Open no pull request"):
        assert text in message["content"]


@pytest.mark.parametrize("rule", [
    "Send no notification", "delete scratch files", "delete them instead", "no PowerShell", "/opt/node24/bin",
    "4 CPUs", "not fixed", "failing test first", "never skip or weaken a test",
])
def test_the_build_prompt_states_the_rules_a_run_broke(created, rule):
    assert rule in created.body["job_config"]["ccr"]["events"][0]["data"]["message"]["content"]


@pytest.mark.parametrize("path", ["~/.claude/agents/builder.md", "~/.agents/skills/x", r"C:\work\app", "d:/app"])
def test_create_refuses_a_brief_that_names_a_path_the_run_lacks(world, path):
    start(world)
    brief = world.tmp / "task.md"
    brief.write_text(f"Follow {path} first.\n", encoding="utf-8")
    done = world.cli("cloud-create", "c1", "--brief", brief)
    assert (done.returncode, done.stdout) == (2, "")
    assert "relative to the repository" in done.stderr


def test_create_takes_a_brief_with_web_and_repository_paths(world):
    start(world)
    brief = world.tmp / "task.md"
    brief.write_text("Read https://example.com/a and claude/docs/x.md.\n", encoding="utf-8")
    assert world.cli("cloud-create", "c1", "--brief", brief).returncode == 0


def test_a_review_prompt_allows_only_the_verdict_file(world):
    without_gemini(world)
    start(world, stage="review")
    done = create(world, "c1", "--builder", "codex")
    content = json.loads(done.stdout)["job_config"]["ccr"]["events"][0]["data"]["message"]["content"]
    assert "Push only the verdict file cloud-verdict/c1.md" in content


@pytest.mark.parametrize(("stage", "provider", "model", "flags", "others", "why"), [
    ("design", "claude", "claude-opus-5-6", (), 0, "only a build or a review"),
    ("build", "codex", "gpt-6.2-sol", (), 0, "not a Claude attempt"),
    ("review", "claude", MODEL, ("--builder", "claude"), 0, "does not name Claude"),
    ("build", "claude", MODEL, (), 8, "8 cloud runs are already open"),
], ids=["visual", "not-claude", "claude-built", "ninth-run"])
def test_create_refuses_what_the_limits_forbid(world, stage, provider, model, flags, others, why):
    start(world, stage=stage, provider=provider, model=model)
    add_rows(world, **{f"run{n}": cloud_row() for n in range(others)})
    done = create(world, "c1", *flags)
    assert done.returncode == 2
    assert why in done.stderr


def test_create_refuses_a_revision_the_run_cannot_fetch(world):
    commit(world.pc, "local.txt", "unpushed", "unpushed")
    start(world)
    done = create(world)
    assert done.returncode == 2
    assert "push the starting revision" in done.stderr


@pytest.mark.parametrize("provider", ["claude-credits", "claudeCredits", "claudelead"])
def test_create_refuses_a_paid_or_extra_claude_instance(world, provider):
    start(world, provider=provider)
    done = create(world)
    assert done.returncode == 2
    assert "not a Claude attempt" in done.stderr


def test_create_refuses_a_second_run_for_one_attempt(created):
    done = create(created)
    assert (done.returncode, done.stdout) == (2, "")
    assert "already has a cloud run" in done.stderr


def test_create_refuses_a_revision_only_another_remote_holds(world):
    git(world.tmp, "init", "-q", "--bare", "-b", "main", "upstream.git")
    git(world.pc, "remote", "add", "upstream", str(world.tmp / "upstream.git"))
    commit(world.pc, "local.txt", "elsewhere", "elsewhere")
    git(world.pc, "push", "-q", "upstream", "HEAD:topic")
    start(world)
    done = create(world)
    assert done.returncode == 2
    assert "push the starting revision" in done.stderr


def test_create_refuses_a_local_attempt(world):
    seed(world.cli, attempts={})
    done = world.cli("attempt-start", "c1", "--task", "c1", "--stage", "build", "--provider", "claude",
                     "--model", MODEL, "--checkout", ".", "--scope", "app",
                     "--brief", write_brief(world.tmp, "c1"))
    assert done.returncode == 0, done.stderr
    assert "--remote-environment cloud" in create(world).stderr


def test_wait_ends_when_the_branch_appears(created):
    head = push_run(created, {"hello.txt": "hi"})
    done = created.cli("cloud-wait", "c1", "--timeout", "30")
    assert (done.returncode, done.stdout.split()) == (0, ["claude/c1", head])


def test_wait_times_out_with_its_own_exit_code(created):
    done = created.cli("cloud-wait", "c1", "--timeout", "0")
    assert done.returncode == 8
    assert "claude/c1 has not appeared" in done.stderr


def test_record_delivers_a_build_from_its_final_commit_message(created):
    head = push_run(created, {"hello.txt": "hi"})
    done = created.cli("cloud-record", "c1")
    assert done.returncode == 0, done.stderr
    stored = receipt(created.cli, "c1")
    assert (stored["remote"]["head"], stored["report"]) == (head, "Add greeting\n\ntests 3 passed")
    assert created.cli("attempt-close", "c1", "accepted").returncode == 0


def test_record_takes_a_review_report_from_the_verdict_file(world):
    without_gemini(world)
    start(world, stage="review")
    assert create(world, "c1", "--builder", "codex").returncode == 0
    push_run(world, {"cloud-verdict/c1.md": "PASS\nno findings\n"}, message="verdict")
    assert world.cli("cloud-record", "c1").returncode == 0
    assert receipt(world.cli, "c1")["report"] == "PASS\nno findings"


def test_record_refuses_a_review_without_its_verdict_file(world):
    without_gemini(world)
    start(world, stage="review")
    assert create(world, "c1", "--builder", "codex").returncode == 0
    push_run(world, {"notes.txt": "looks fine"})
    assert "cloud-verdict/c1.md is missing" in world.cli("cloud-record", "c1").stderr


def test_record_refuses_a_branch_that_left_the_starting_revision(created):
    git(created.run, "switch", "-q", "--orphan", "claude/c1")
    commit(created.run, "hello.txt", "hi", "unrelated")
    git(created.run, "push", "-q", "origin", "claude/c1")
    done = created.cli("cloud-record", "c1")
    assert done.returncode == 2
    assert "does not build on the starting revision" in done.stderr
    assert "delivered" not in receipt(created.cli, "c1")


def test_record_is_accepted_once(created):
    push_run(created, {"hello.txt": "hi"})
    assert created.cli("cloud-record", "c1").returncode == 0
    assert "already delivered" in created.cli("cloud-record", "c1").stderr


def test_config_schema_declares_the_cloud_environment():
    fields = json.loads(SCHEMA.read_text(encoding="utf-8"))["$defs"]["user"]["properties"]
    assert fields["cloud_environment_id"]["type"] == "string"


def test_the_docs_point_leads_at_the_cloud_commands():
    text = (FLOWSTATE / "adapters" / "t3-workers.md").read_text(encoding="utf-8")
    for command in ("--cloud-eligible", "cloud-create", "cloud-wait", "cloud-record"):
        assert command in text

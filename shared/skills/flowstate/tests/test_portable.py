"""The installed copy of Flowstate names no person and no checkout, and its lint cannot pass by checking nothing."""
import re
import shutil
from pathlib import Path

from _fresh_helpers import FLOWSTATE, run, sandbox_env

INSTALLED_LINT = Path("skills") / "flowstate" / "scripts" / "portability_lint.py"


def installed_skills(installed_home):
    return installed_home / ".claude" / "skills"


def lint_installed(skills, home):
    return run([skills / "flowstate" / "scripts" / "portability_lint.py"], sandbox_env(home), home)


def test_the_installed_copy_lints_its_own_skill_folders_and_is_clean(installed_home):
    done = lint_installed(installed_skills(installed_home), installed_home)

    assert done.returncode == 0, done.stdout
    assert re.fullmatch(r"portability lint: clean \((\d+) files\)", done.stdout.strip())
    assert int(re.search(r"\((\d+) files", done.stdout).group(1)) > 0


def test_a_person_added_to_the_installed_copy_is_found(installed_home, tmp_path):
    skills = tmp_path / "skills"
    shutil.copytree(installed_skills(installed_home), skills)
    (skills / "lead" / "SKILL.md").write_text("Ask Ownerprobe first.\n", encoding="utf-8")

    done = run([skills / "flowstate" / "scripts" / "portability_lint.py"],
               {**sandbox_env(tmp_path), "FLOWSTATE_LINT_NAMES": "Ownerprobe"}, tmp_path)

    assert done.returncode == 1
    assert "lead/SKILL.md:1: user name: Ownerprobe" in done.stdout


def test_with_no_names_configured_a_plain_owner_is_not_flagged(installed_home, tmp_path):
    skills = tmp_path / "skills"
    shutil.copytree(installed_skills(installed_home), skills)
    (skills / "lead" / "SKILL.md").write_text("Ask Owner first.\n", encoding="utf-8")

    done = lint_installed(skills, tmp_path)

    assert done.returncode == 0, done.stdout


def test_a_checkout_path_added_to_the_installed_copy_is_found(installed_home, tmp_path):
    skills = tmp_path / "skills"
    shutil.copytree(installed_skills(installed_home), skills)
    (skills / "coordinator" / "SKILL.md").write_text("Run ~/Github\x2fagent-config/x.py\n", encoding="utf-8")

    done = lint_installed(skills, tmp_path)

    assert done.returncode == 1
    assert "coordinator/SKILL.md:1: checkout path" in done.stdout


def test_a_lint_that_finds_no_skill_files_fails_instead_of_printing_clean(tmp_path):
    script = tmp_path / INSTALLED_LINT
    script.parent.mkdir(parents=True)
    shutil.copy(FLOWSTATE / "scripts" / "portability_lint.py", script)

    done = run([script], sandbox_env(tmp_path), tmp_path)

    assert done.returncode == 1
    assert "clean" not in done.stdout and "no skill files" in done.stdout


def test_t3_steps_are_flagged_in_prose_and_json_but_not_in_python(tmp_path):
    skills = tmp_path / "skills"
    (skills / "lead").mkdir(parents=True)
    for name, text in {"a.md": "t3_thread_send\n", "b.json": '{"x": "t3_thread_send"}\n',
                       "c.py": 'CALL = "t3_thread_send"\n'}.items():
        (skills / "lead" / name).write_text(text, encoding="utf-8")
    script = skills / "flowstate" / "scripts" / "portability_lint.py"
    script.parent.mkdir(parents=True)
    shutil.copy(FLOWSTATE / "scripts" / "portability_lint.py", script)

    done = run([script], sandbox_env(tmp_path), tmp_path)

    assert sorted(line.split(":")[0] for line in done.stdout.splitlines()) == ["lead/a.md", "lead/b.json"]


def test_root_installer_does_not_report_written_after_a_failed_install(tmp_path):
    installer = FLOWSTATE.parents[2] / "install.py"
    done = run([installer, "--user-home", tmp_path, "--repo", tmp_path / "missing"],
               sandbox_env(tmp_path), tmp_path)
    assert done.returncode != 0
    assert "written" not in done.stdout
    assert not (tmp_path / ".flowstate/config.json").exists()

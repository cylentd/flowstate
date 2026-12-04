"""CLI: `generate` writes one file per configured target; `check` verifies each. --out is required."""
import argparse
import os
import pathlib
import sys

from adapters import agents_md, claude_code
from adapters.agents_md import ProvenanceError, verify
from adapters.new_file import keep_mode, new_temp
from contracts.config import (ConfigError, TARGET_AGENTS_MD, TARGET_CLAUDE_CODE, load_config,
                              read_utf8)
from core.constants import FRAMEWORK_VERSION
from core.sections import SectionError, parse_sections
from core.select import select

EXIT_OK = 0
EXIT_CHECK_FAILED = 1
EXIT_BAD_INPUT = 2
EXIT_REFUSED = 3
GENERATED_MARKS = {agents_md.OUTPUT_NAME: agents_md.BANNER, claude_code.OUTPUT_NAME: claude_code.NOTE}
REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
DEFAULT_SOURCE = REPO_ROOT / "standards" / "baseline.md"
ENCODING = "utf-8"


def build_parser():
    parser = argparse.ArgumentParser(prog="python -m app.generate")
    parser.add_argument("command", choices=("generate", "check"))
    parser.add_argument("--config", required=True, type=pathlib.Path)
    parser.add_argument("--out", required=True, type=pathlib.Path,
                        help="directory that receives the generated files")
    parser.add_argument("--source", type=pathlib.Path, default=DEFAULT_SOURCE,
                        help="standards source (default: the repo's standards/baseline.md)")
    return parser


def source_label(path):
    """Repo-relative POSIX path when the source is inside the repo, else the bare file name."""
    try:
        return path.resolve().relative_to(REPO_ROOT).as_posix()
    except ValueError:
        return path.name


def expected_files(config_path, source_path):
    """{file name: text} for each configured target, AGENTS.md first."""
    config = load_config(config_path)
    if config.framework_version not in (None, FRAMEWORK_VERSION):
        raise ConfigError(f"{config_path}: pins framework version {config.framework_version}; "
                          f"this checkout is {FRAMEWORK_VERSION}")
    sections = parse_sections(read_utf8(source_path))
    chosen = select(sections, config.baseline)
    files = {}
    if TARGET_AGENTS_MD in config.targets:
        files[agents_md.OUTPUT_NAME] = agents_md.render(chosen, source_label(source_path))
    if TARGET_CLAUDE_CODE in config.targets:
        files[claude_code.OUTPUT_NAME] = claude_code.render()
    return files


def atomic_write_bytes(path, data):
    """Write to a temp file beside `path`, then replace it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = new_temp(path.parent, ".gen-", ".tmp")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        keep_mode(path, tmp)
        os.replace(tmp, path)
    except BaseException:
        pathlib.Path(tmp).unlink(missing_ok=True)
        raise


def is_hand_written(target):
    """True when a file exists at `target` without this tool's mark. A directory is not one."""
    if not target.is_file():
        return False
    try:
        return not target.read_bytes().startswith(GENERATED_MARKS[target.name].encode(ENCODING))
    except OSError:
        return True


def check(expected, target):
    """Return a failure message, or None when the file is whole and current.

    AGENTS.md is verified by its provenance header, then against a fresh render; every other
    file by exact bytes."""
    if not target.is_file():
        return f"{target}: missing; run generate"
    try:
        actual = target.read_bytes().decode(ENCODING)
    except UnicodeDecodeError:
        return f"{target}: not valid UTF-8; the file is corrupted, move it away and run generate"
    except OSError as exc:
        return f"{target}: cannot read ({exc.strerror or exc})"
    if target.name == agents_md.OUTPUT_NAME:
        try:
            verify(actual)
        except ProvenanceError as exc:
            return f"{target}: {exc}"
    if actual != expected:
        if target.name == agents_md.OUTPUT_NAME:
            return f"{target}: stale against current sources; run generate"
        return f"{target}: differs from the generated content (hand-edited or stale); run generate"
    return None


def warn_unselected(out_dir, files):
    for name in (agents_md.OUTPUT_NAME, claude_code.OUTPUT_NAME):
        if name not in files and (out_dir / name).exists():
            print(f"warning: {out_dir / name} exists but its target is not selected by the config; "
                  f"it is not checked", file=sys.stderr)


def run_generate(out_dir, files):
    foreign = [out_dir / name for name in files if is_hand_written(out_dir / name)]
    for target in foreign:
        print(f"refused: {target}: hand-written; move it away, or use `app.setup install --adopt`",
              file=sys.stderr)
    if foreign:
        return EXIT_REFUSED
    for name, text in files.items():
        target = out_dir / name
        try:
            atomic_write_bytes(target, text.encode(ENCODING))
        except OSError as exc:
            print(f"error: cannot write {target}: {exc.strerror or exc}; generate did not finish",
                  file=sys.stderr)
            return EXIT_BAD_INPUT
        print(f"wrote {target}")
    return EXIT_OK


def run_check(out_dir, files):
    problems = [p for name, text in files.items() if (p := check(text, out_dir / name))]
    warn_unselected(out_dir, files)
    for problem in problems:
        print(f"check failed: {problem}", file=sys.stderr)
    if problems:
        return EXIT_CHECK_FAILED
    for name in files:
        print(f"ok: {out_dir / name}")
    return EXIT_OK


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        files = expected_files(args.config, args.source)
    except (ConfigError, SectionError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_BAD_INPUT
    run = run_generate if args.command == "generate" else run_check
    return run(args.out, files)


if __name__ == "__main__":
    sys.exit(main())

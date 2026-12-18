"""Collect pytest node IDs by source line from a clean coverage run."""
import os
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory


def collect(run, files, root, path):
    """Return (code, output tail, line map), or None when the coverage source is unavailable."""
    baseline = getattr(run, "coverage_baseline", None)
    if baseline is None or find_spec("pytest_cov") is None:
        return None
    with TemporaryDirectory(prefix=".mutate-cov-", dir=root) as scratch:
        data_file = str(Path(scratch, "coverage"))
        code, tail = baseline(files, extra=("--cov=.", "--cov-context=test", "--cov-report="),
                              environment={**os.environ, "COVERAGE_FILE": data_file,
                                           "PYTHONDONTWRITEBYTECODE": "1"})
        if code and "unrecognized arguments" in tail and "--cov-context" in tail:
            return None
        return code, tail, None if code else read_contexts(data_file, root, path)


def read_contexts(data_file, root, path):
    from coverage import CoverageData
    from coverage.exceptions import CoverageException

    if not Path(data_file).is_file():
        return None
    data = CoverageData(basename=data_file)
    try:
        data.read()
        source = next((name for name in data.measured_files()
                       if Path(root, name).resolve() == Path(path).resolve()), None)
        return {line: node_ids(contexts) for line, contexts in data.contexts_by_lineno(source).items()} if source else {}
    except CoverageException:
        return None


def node_ids(contexts):
    return sorted({node for context in contexts for node, _, phase in [context.rpartition("|")]
                   if phase in {"setup", "run", "teardown"}})

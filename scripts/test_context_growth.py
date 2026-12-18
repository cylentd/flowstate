"""Tests for context_growth: per-turn context size and the biggest growth sources."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import context_growth as cg  # noqa: E402


def _assistant(req, inp, cr, cc, blocks):
    return {"type": "assistant", "requestId": req,
            "message": {"usage": {"input_tokens": inp, "cache_read_input_tokens": cr,
                                  "cache_creation_input_tokens": cc}, "content": blocks}}


def _tool_use(tid, name, **inp):
    return {"type": "tool_use", "id": tid, "name": name, "input": inp}


def _result(tid, text):
    return {"type": "user", "message": {"content": [
        {"type": "tool_result", "tool_use_id": tid, "content": text}]}}


def _write(rows):
    f = tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False, encoding="utf-8")
    for r in rows:
        f.write(json.dumps(r) + "\n")
    f.close()
    return Path(f.name)


class ContextGrowthTests(unittest.TestCase):
    def test_turn_tokens_sum_input_and_cache_and_dedupe_blocks_of_one_request(self):
        p = _write([
            _assistant("r1", 2, 100, 50, [{"type": "text", "text": "a"}]),
            _assistant("r1", 2, 100, 50, [_tool_use("t1", "Read", file_path="x")]),
            _result("t1", "z" * 4000),
            _assistant("r2", 3, 150, 4000, [{"type": "text", "text": "b"}]),
        ])
        turns = cg.turns(p)
        self.assertEqual([t["tokens"] for t in turns], [152, 4153])

    def test_biggest_addition_names_tool_and_bytes(self):
        p = _write([
            _assistant("r1", 1, 0, 10, [_tool_use("t1", "Read", file_path="a"),
                                        _tool_use("t2", "Bash", command="git log")]),
            _result("t1", "x" * 100),
            _result("t2", "y" * 9000),
            _assistant("r2", 1, 10, 3000, [{"type": "text", "text": "ok"}]),
        ])
        t = cg.turns(p)[1]
        self.assertEqual(t["top"][0], "Bash")
        self.assertGreaterEqual(t["top"][1], 9000)

    def test_totals_by_source_rank_largest_first(self):
        p = _write([
            _assistant("r1", 1, 0, 10, [_tool_use("t1", "Read", file_path="a")]),
            _result("t1", "x" * 400),
            _assistant("r2", 1, 0, 20, [_tool_use("t2", "Bash", command="c")]),
            _result("t2", "y" * 4000),
            _assistant("r3", 1, 0, 30, [{"type": "text", "text": "done"}]),
        ])
        ranked = cg.totals_by_source(p)
        self.assertEqual(ranked[0][0], "Bash")
        self.assertEqual(ranked[0][1], 4000)
        self.assertEqual(ranked[1][0], "Read")

    def test_summary_is_capped_at_twenty_lines(self):
        rows = []
        for i in range(200):
            rows += [_assistant(f"r{i}", 1, i * 10, 5, [_tool_use(f"t{i}", "Bash", command="c")]),
                     _result(f"t{i}", "y" * (i + 1))]
        out = cg.summary(_write(rows))
        self.assertLessEqual(len(out.splitlines()), 20)

    def test_find_transcript_by_worktree_fragment(self):
        with tempfile.TemporaryDirectory() as d:
            proj = Path(d) / "C--x--t3-worktrees-r-lead-r-89-abc"
            proj.mkdir()
            (proj / "s1.jsonl").write_text("{}\n", encoding="utf-8")
            self.assertEqual(cg.find_transcript("lead-r-89", Path(d)), proj / "s1.jsonl")


if __name__ == "__main__":
    unittest.main()

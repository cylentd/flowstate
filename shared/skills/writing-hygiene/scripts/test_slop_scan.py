import subprocess
import sys
from pathlib import Path

from slop_scan import load_patterns, scan

SCRIPT = Path(__file__).with_name("slop_scan.py")


def _write(tmp_path, text, name="page.txt"):
    p = tmp_path / name
    p.write_text(text, encoding="utf-8")

    return str(p)


def _phrases(path):
    findings, _ = scan(path)

    return [f for f in findings if f["kind"] == "phrase"]


def _labels(path):
    return [f["label"] for f in _phrases(path)]


def _filler(words):
    return " ".join(["word"] * words)


def test_every_pattern_compiles_and_has_a_label():
    phrases, limits = load_patterns()
    assert len(phrases) >= 20
    assert all(label for label, _ in phrases)
    assert limits["em_dash_per_100_words"] > 0


def test_plain_text_phrase_reports_its_line(tmp_path):
    path = _write(tmp_path, "Plain opening.\n\nLet's delve into the build.\n")
    findings = _phrases(path)
    assert [f["label"] for f in findings] == ["delve"]
    assert findings[0]["line"] == 3


def test_clean_text_has_no_findings(tmp_path):
    text = "Caches Docker layers between CI runs.\nAn unchanged image never rebuilds.\n"
    findings, words = scan(_write(tmp_path, text))
    assert findings == []
    assert words == 11


def test_word_boundaries_avoid_false_hits(tmp_path):
    text = "Take the elevator. The pivotally mounted arm. Unlocked doors stay open.\n"
    assert _labels(_write(tmp_path, text)) == []


def test_contrast_framing_is_flagged(tmp_path):
    text = (
        "It is not just fast, but cheap.\n\n"
        "It's not a tool, it's a platform.\n\n"
        "This isn't a tool. It's a platform.\n\n"
        "Not only quick but also safe.\n"
    )
    labels = _labels(_write(tmp_path, text))
    assert labels.count("not just X, but Y") == 2
    assert labels.count("it's not X, it's Y") == 2


def test_closing_contrast_is_flagged_but_plain_not_is_not(tmp_path):
    text = (
        "A balance change can be tested, not argued.\n\n"
        "It pings the moment it is back.\n\n"
        "Weak evidence is not used.\n"
    )
    labels = _labels(_write(tmp_path, text))
    assert labels == ["closing ', not Y' contrast", "the moment it"]


def test_curly_apostrophe_matches(tmp_path):
    text = "Whether you’re a beginner or a pro.\n"
    assert _labels(_write(tmp_path, text)) == ["whether you're a ..."]


def test_phrase_split_by_line_wrap_is_found(tmp_path):
    path = _write(tmp_path, "The result is a\ntestament to the team.\n")
    findings = _phrases(path)
    assert [f["label"] for f in findings] == ["testament to"]
    assert findings[0]["line"] == 1


def test_html_phrase_split_by_inline_tag_is_found(tmp_path):
    html = "<p><strong>Not just</strong> fast,\nbut <em>cheap</em>.</p>\n"
    assert _labels(_write(tmp_path, html, "page.html")) == ["not just X, but Y"]


def test_html_block_tags_separate_sentences(tmp_path):
    html = "<li>Not just this one</li><li>but that one</li>\n"
    assert _labels(_write(tmp_path, html, "page.html")) == []


def test_html_skips_code_script_and_style(tmp_path):
    html = (
        "<html><head><style>.robust { color: red }</style></head>\n"
        "<body>\n"
        "<script>const seamless = true;</script>\n"
        '<pre>delve <span title="robust">x</span></pre><code>leverage</code>\n'
        "<p>A seamless experience.</p>\n"
        "</body></html>\n"
    )
    findings = _phrases(_write(tmp_path, html, "page.html"))
    assert [f["label"] for f in findings] == ["seamless"]
    assert findings[0]["line"] == 5


def test_html_scans_visible_attributes(tmp_path):
    html = '<img src="a.png" alt="A cutting-edge chart">\n'
    assert _labels(_write(tmp_path, html, "page.html")) == ["cutting-edge"]


def test_html_multiline_text_keeps_line_numbers(tmp_path):
    html = "<p>\nFirst line.\nSecond line is robust.\n</p>\n"
    assert _phrases(_write(tmp_path, html, "page.html"))[0]["line"] == 3


def test_html_with_little_visible_copy_is_flagged(tmp_path):
    html = '<div id="app"></div><script>render("A robust, seamless page")</script>\n'
    findings, words = scan(_write(tmp_path, html, "page.html"))
    assert [f["kind"] for f in findings] == ["low-copy"]
    assert words == 0


def test_html_with_enough_copy_is_not_low_copy(tmp_path):
    html = f"<p>{_filler(60)}</p>\n"
    findings, _ = scan(_write(tmp_path, html, "page.html"))
    assert findings == []


def test_markdown_skips_code_and_hidden_text(tmp_path):
    md = (
        "---\n"
        "title: A robust guide\n"
        "---\n"
        "# Guide\n"
        "\n"
        "```\n"
        "delve\n"
        "```\n"
        "\n"
        "    indented seamless code\n"
        "\n"
        "<!-- a cutting-edge\n"
        "comment -->\n"
        "Use `leverage` flag. See [notes](/deep-dive).\n"
        "\n"
        "In summary, done.\n"
    )
    findings = _phrases(_write(tmp_path, md, "README.md"))
    assert [f["label"] for f in findings] == ["in summary / in conclusion"]
    assert findings[0]["line"] == 16


def test_em_dash_density_over_limit_is_flagged(tmp_path):
    text = (_filler(40) + " — ") * 5
    findings, _ = scan(_write(tmp_path, text))
    assert [f["kind"] for f in findings] == ["em-dash"]


def test_em_dash_density_under_limit_is_clean(tmp_path):
    text = _filler(300) + " — " + _filler(10)
    findings, _ = scan(_write(tmp_path, text))
    assert findings == []


def test_em_dash_ignored_below_min_words(tmp_path):
    findings, _ = scan(_write(tmp_path, "Short — very — dashy."))
    assert findings == []


def _run(*args):
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args], capture_output=True, text=True
    )


def test_cli_exit_codes_and_word_count(tmp_path):
    clean = _write(tmp_path, "Plain words.\n", "clean.txt")
    dirty = _write(tmp_path, "A robust plan.\n", "dirty.txt")
    clean_run = _run(clean)
    assert clean_run.returncode == 0
    assert "2 words scanned" in clean_run.stdout
    dirty_run = _run(dirty)
    assert dirty_run.returncode == 1
    assert "dirty.txt:1" in dirty_run.stdout
    assert _run(str(tmp_path / "missing.txt")).returncode == 2
    assert _run().returncode == 2

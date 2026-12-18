def test_pure_arithmetic(tmp_path):
    (tmp_path / "scratch.txt").write_text("made by the test")
    assert (tmp_path / "scratch.txt").read_text() == "made by the test"
    assert sum(range(4)) == 6

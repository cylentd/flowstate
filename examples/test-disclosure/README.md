# A disclosed test change

A two-commit repository: a weak test, then the same test made stronger. The second commit carries a `Test-Tightened:` trailer. The demo lists it and shows the diff the reviewer compares it to.

Run it from the repository root, with a directory that does not exist yet:

```
python examples/test-disclosure/demo.py /tmp/disclosure-demo
```

Output:

```
$ git log --extended-regexp --grep='^(Test-Reapproved|Test-Tightened):' --format='%h %s%n%b'
1f21c32 Tighten the count test
Test-Tightened: test_count asserts the exact count, not just a positive one

$ git diff HEAD~1 HEAD -- test_code.py   # the reviewer compares this to the disclosure
diff --git a/test_code.py b/test_code.py
index db1ef98..1da6917 100644
--- a/test_code.py
+++ b/test_code.py
@@ -2,4 +2,4 @@ from code import count
 
 
 def test_count():
-    assert count('a b') > 0
+    assert count('a b') == 2
```

The reviewer's check: the diff replaces `> 0` with `== 2`, which matches "asserts the exact count". Nothing is skipped, removed or widened. Hashes differ per run.

The convention is in [Test disclosures](../../.claude/skills/flowstate/README.md#test-disclosures).

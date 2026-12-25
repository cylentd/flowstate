"""Tests for honest_text.py, through honest_tests.check_text: JS/TS and Java test files."""
import os
import sys
import textwrap

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import honest_tests  # noqa: E402


def found(name, src):
    """[(line, code)] the checker reports for `src` saved as `name`."""
    out = honest_tests.check_text(name, textwrap.dedent(src))
    return sorted((f.line, f.code) for f in out)


# ---------------------------------------------------------------- JS / TS

JS_CASES = [
    ("sleep: waitForTimeout", """\
        test("a", async ({ page }) => {
          await page.waitForTimeout(500);
          expect(await page.title()).toBe("x");
        });
        """, [(2, "SLEEP")]),
    ("sleep: promise around setTimeout", """\
        it("a", async () => {
          await new Promise(r => setTimeout(r, 100));
          expect(1).toBe(2 - 1);
        });
        """, [(2, "SLEEP")]),
    ("sleep: promise with a block arrow", """\
        it("a", async () => {
          await new Promise((resolve) => { setTimeout(resolve, 100); });
          expect(1).toBe(2 - 1);
        });
        """, [(2, "SLEEP")]),
    ("sleep: sleep helper", """\
        it("a", async () => {
          await sleep(100);
          expect(1).toBe(2 - 1);
        });
        """, [(2, "SLEEP")]),
    ("sleep: waiting on a locator is fine", """\
        test("a", async ({ page }) => {
          await expect(page.locator("#x")).toBeVisible();
        });
        """, []),
    ("sleep: in a comment or string", """\
        it("a", () => {
          // page.waitForTimeout(5)
          const s = "await sleep(3)";
          expect(s).toBe("await sleep(3) ");
        });
        """, []),
    ("sleep: opt-out with a reason", """\
        it("a", async () => {
          await sleep(100); // honest: allow SLEEP the stub models 100 ms of latency
          expect(1).toBe(2 - 1);
        });
        """, []),
    ("skip: it.skip", """\
        it.skip("a", () => {
          expect(1).toBe(2 - 1);
        });
        """, [(1, "SKIP")]),
    ("skip: test.skip", """\
        test.skip("a", () => {
          expect(1).toBe(2 - 1);
        });
        """, [(1, "SKIP")]),
    ("skip: describe.skip", """\
        describe.skip("a", () => {
          it("b", () => { expect(1).toBe(2 - 1); });
        });
        """, [(1, "SKIP")]),
    ("skip: xit and xdescribe", """\
        xdescribe("a", () => {
          xit("b", () => { expect(1).toBe(2 - 1); });
        });
        """, [(1, "SKIP"), (2, "SKIP")]),
    ("skip: playwright conditional skip with a reason is allowed", """\
        test("a", async ({ page }) => {
          test.skip(process.platform === "win32", "posix only");
          expect(1).toBe(2 - 1);
        });
        """, []),
    ("skip: a normal test", """\
        it("skips nothing", () => {
          expect(1).toBe(2 - 1);
        });
        """, []),
    ("focus: it.only", """\
        it.only("a", () => {
          expect(1).toBe(2 - 1);
        });
        """, [(1, "FOCUS")]),
    ("focus: test.only", """\
        test.only("a", () => {
          expect(1).toBe(2 - 1);
        });
        """, [(1, "FOCUS")]),
    ("focus: describe.only", """\
        describe.only("a", () => {
          it("b", () => { expect(1).toBe(2 - 1); });
        });
        """, [(1, "FOCUS")]),
    ("focus: test.describe.only", """\
        test.describe.only("a", () => {
          test("b", () => { expect(1).toBe(2 - 1); });
        });
        """, [(1, "FOCUS")]),
    ("focus: fit and fdescribe", """\
        fdescribe("a", () => {
          fit("b", () => { expect(1).toBe(2 - 1); });
        });
        """, [(1, "FOCUS"), (2, "FOCUS")]),
    ("focus: the word only in a title", """\
        it("only works when loaded", () => {
          expect(1).toBe(2 - 1);
        });
        """, []),
    ("noassert: no expectation", """\
        it("a", () => {
          doThing();
        });
        """, [(1, "NOASSERT")]),
    ("noassert: expect", """\
        it("a", () => {
          expect(doThing()).toBe(3);
        });
        """, []),
    ("noassert: assert module", """\
        it("a", () => {
          assert.equal(doThing(), 3);
        });
        """, []),
    ("noassert: playwright expect", """\
        test("a", async ({ page }) => {
          await expect(page).toHaveTitle(/x/);
        });
        """, []),
    ("noassert: supertest .expect", """\
        it("a", () => {
          return request(app).get("/").expect(200);
        });
        """, []),
    ("noassert: playwright waitForFunction", """\
        test("a", async ({ page }) => {
          await page.waitForFunction(() => window.ready === true);
        });
        """, []),
    ("noassert: it.todo has no body", """\
        it.todo("a");
        """, []),
    ("noassert: only the empty test in a describe", """\
        describe("a", () => {
          it("b", () => { expect(f()).toBe(3); });
          it("c", () => {
            f();
          });
        });
        """, [(3, "NOASSERT")]),
    ("noassert: regex .test is not a test", """\
        const ok = /a/.test("a");
        """, []),
    ("noassert: opt-out with a reason", """\
        it("a", () => { // honest: allow NOASSERT passes if nothing throws
          doThing();
        });
        """, []),
    ("tautology: toBe same text", """\
        it("a", () => {
          expect(x).toBe(x);
        });
        """, [(2, "TAUTOLOGY")]),
    ("tautology: toEqual same text", """\
        it("a", () => {
          expect(a.b).toEqual(a.b);
        });
        """, [(2, "TAUTOLOGY")]),
    ("tautology: true is true", """\
        it("a", () => {
          expect(true).toBe(true);
        });
        """, [(2, "TAUTOLOGY")]),
    ("tautology: different text", """\
        it("a", () => {
          expect(x).toBe(y);
        });
        """, []),
    ("tautology: .not is a different claim", """\
        it("a", () => {
          expect(x).not.toBe(x);
        });
        """, []),
]


@pytest.mark.parametrize("src,expected", [c[1:] for c in JS_CASES], ids=[c[0] for c in JS_CASES])
def test_js_cases(src, expected):
    assert found("sample.test.js", src) == expected


def test_typescript_is_checked_too():
    assert found("sample.spec.ts", """\
        it.only("a", async () => {
          expect(1).toBe(1 as number);
        });
        """) == [(1, "FOCUS")]


# ---------------------------------------------------------------- Java

JAVA_CASES = [
    ("sleep: Thread.sleep", """\
        class FooTest {
            @Test
            void waits() throws Exception {
                Thread.sleep(500);
                assertEquals(2, 1 + 1);
            }
        }
        """, [(4, "SLEEP")]),
    ("sleep: TimeUnit sleep", """\
        class FooTest {
            @Test
            void waits() throws Exception {
                TimeUnit.SECONDS.sleep(1);
                assertEquals(2, 1 + 1);
            }
        }
        """, [(4, "SLEEP")]),
    ("skip: bare @Disabled", """\
        class FooTest {
            @Disabled
            @Test
            void a() {
                assertEquals(2, 1 + 1);
            }
        }
        """, [(2, "SKIP")]),
    ("skip: @Disabled()", """\
        class FooTest {
            @Disabled()
            @Test
            void a() {
                assertEquals(2, 1 + 1);
            }
        }
        """, [(2, "SKIP")]),
    ("skip: @Disabled with a value", """\
        class FooTest {
            @Disabled("flaky, see #123")
            @Test
            void a() {
                assertEquals(2, 1 + 1);
            }
        }
        """, []),
    ("skip: @Disabled with named value", """\
        class FooTest {
            @Disabled(value = "flaky, see #123")
            @Test
            void a() {
                assertEquals(2, 1 + 1);
            }
        }
        """, []),
    ("skip: junit4 @Ignore", """\
        class FooTest {
            @Ignore
            @Test
            public void a() {
                assertEquals(2, 1 + 1);
            }
        }
        """, [(2, "SKIP")]),
    ("noassert: no assertion", """\
        class FooTest {
            @Test
            void a() {
                service.run();
            }
        }
        """, [(2, "NOASSERT")]),
    ("noassert: assertEquals", """\
        class FooTest {
            @Test
            void a() {
                assertEquals(3, service.run());
            }
        }
        """, []),
    ("noassert: assertThat", """\
        class FooTest {
            @Test
            void a() {
                assertThat(service.run()).isEqualTo(3);
            }
        }
        """, []),
    ("noassert: mockito verify", """\
        class FooTest {
            @Test
            void a() {
                service.run();
                verify(repo).save(any());
            }
        }
        """, []),
    ("noassert: assertThrows", """\
        class FooTest {
            @Test
            void a() {
                assertThrows(IllegalStateException.class, () -> service.run());
            }
        }
        """, []),
    ("noassert: junit4 expected", """\
        class FooTest {
            @Test(expected = IllegalStateException.class)
            public void a() {
                service.run();
            }
        }
        """, []),
    ("noassert: disabled test is reported once, as SKIP", """\
        class FooTest {
            @Disabled
            @Test
            void a() {
                service.run();
            }
        }
        """, [(2, "SKIP")]),
    ("noassert: assertion text in a comment does not count", """\
        class FooTest {
            @Test
            void a() {
                // assertEquals(3, service.run());
                service.run();
            }
        }
        """, [(2, "NOASSERT")]),
    ("noassert: opt-out with a reason", """\
        class FooTest {
            @Test // honest: allow NOASSERT smoke test, passes if nothing throws
            void a() {
                service.run();
            }
        }
        """, []),
    ("tautology: assertTrue(true)", """\
        class FooTest {
            @Test
            void a() {
                assertTrue(true);
            }
        }
        """, [(4, "TAUTOLOGY")]),
    ("tautology: assertEquals(x, x)", """\
        class FooTest {
            @Test
            void a() {
                assertEquals(x, x);
            }
        }
        """, [(4, "TAUTOLOGY")]),
]


@pytest.mark.parametrize("src,expected", [c[1:] for c in JAVA_CASES], ids=[c[0] for c in JAVA_CASES])
def test_java_cases(src, expected):
    assert found("FooTest.java", src) == expected


# ---------------------------------------------------------------- equality on a large object


def in_test(line):
    return found("sample.test.js", f'it("a", () => {{\n  {line}\n}});\n')


@pytest.mark.parametrize("line", [
    "assert.equal(scene.getObjectByName(x), undefined);",
    "assert.strictEqual(scene.getObjectById(7), null);",
    "assert.deepEqual(world.scene.getObjectByProperty('uuid', id), mesh);",
    "assert.deepStrictEqual(mesh, scene.getObjectByName(`a(${x})`), 'gone');",
    "assert.equal(document.querySelector('.row'), null);",
    "assert.equal(document.getElementById('hud')!, null);",
    "assert.equal(root.querySelectorAll('li'), before);",
    "assert.equal(await page.scene().getObjectByName(x), undefined);",
    "assert.strict.equal(game?.scene.getObjectByName(x), undefined);",
])
def test_equality_on_a_scene_or_dom_lookup_is_flagged(line):
    assert in_test(line) == [(2, "BIG_EQUAL")]


@pytest.mark.parametrize("line", [
    "assert.ok(!scene.getObjectByName(x));",
    "assert.equal(scene.getObjectByName(x).visible, true);",
    "assert.equal(document.querySelector('p').textContent, 'hi');",
    "assert.equal(!scene.getObjectByName(x), true);",
    "assert.equal(typeof scene.getObjectByName(x), 'undefined');",
    "assert.equal(scene.getObjectByName(x) === undefined, true);",
    "assert.equal(count, 3);",
    "assert.equal(items.find(isOld), undefined);",
    "assert.equal(n, 1, scene.getObjectByName(x));",
    "assert.equal(label, 'scene.getObjectByName(x)');",
    "assert.notEqual(scene.getObjectByName(x), undefined);",
    "assert.equal(scene.getObjectByName(x), undefined); // honest: allow BIG_EQUAL two nodes",
])
def test_scalar_and_boolean_comparisons_are_not_flagged(line):
    assert in_test(line) == []

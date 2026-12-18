"""Check that every rule ID the spec cites resolves to a rule it defines.

Usage: python3 check_spec.py [spec-folder-or-file]   (defaults to the folder beside this file)
A folder is read as the parts README.md lists, in that order; IDs resolve across all of them.
Exit 0 when clean, 1 when any problem is found.

Not checked: bare "step N", "task N", and "Building-agent rule N" references;
Unknowns (U1-U12) and adoption steps (A1-A6); and whether a citation's meaning
agrees with the rule it cites.
"""
import re
import sys
from collections import defaultdict
from pathlib import Path

DEFAULT_SPEC = Path(__file__).resolve().parent
LABELLED_LAYERS = ("3.", "4.")
SUMMARY_TABLES = ("3.11", "4.11")
TASK_HEADINGS = ("Agent tasks", "Build tasks")


def _numbered_prefix(h2, h3, h3_title):
    if h3 and h3.startswith("5."):
        return h3 + "."
    if h3_title not in TASK_HEADINGS:
        return None
    for heading, prefix in (("Layer 0", "L0."), ("Layer 1", "L1."), ("Layer 2", "L2."),
                            ("Memory", "Mem."), ("Governance", "Gov.")):
        if h2 and h2.startswith(heading):
            return prefix
    return None


def check(text):
    return check_parts([(None, text)])


def check_parts(parts):
    defined, sections, problems = set(), set(), []
    labels_by_section = defaultdict(list)
    numbered_by_list = defaultdict(list)

    for name, text in parts:
        h2 = h3 = h3_title = None
        in_fence = False

        for i, line in enumerate(text.split("\n"), 1):
            where = f"line {i}" if name is None else f"{name} line {i}"
            if line.startswith("```"):
                in_fence = not in_fence
                continue
            if in_fence:
                continue
            if line.startswith("# "):
                h2 = h3 = h3_title = None
                continue
            m2 = re.match(r"^## (.*)", line)
            if m2:
                h2, h3, h3_title = m2.group(1), None, None
                continue
            if line.startswith("### "):
                h3_title = line[len("### "):].strip()
                m3 = re.match(r"^(\d+\.\d+)\b", h3_title)
                h3 = m3.group(1) if m3 else None
                if h3:
                    sections.add(h3)
                    defined.add(h3 + ".0")
                continue

            label = re.match(r"^- \[(\d+\.\d+\.\d+)\]", line)
            if label:
                rid = label.group(1)
                if rid in defined:
                    problems.append(f"{where}: duplicate label {rid}")
                defined.add(rid)
                section, number = rid.rsplit(".", 1)
                labels_by_section[section].append(int(number))
                if h3 and section != h3:
                    problems.append(f"{where}: label {rid} under section {h3}")
                continue

            if h3 and h3.startswith(LABELLED_LAYERS) and h3 not in SUMMARY_TABLES:
                if re.match(r"^- (?!\[)", line):
                    problems.append(f"{where}: unlabeled rule bullet in {h3}: {line[:60]}")

            numbered = re.match(r"^(\d+)\. ", line)
            prefix = _numbered_prefix(h2, h3, h3_title)
            if numbered and prefix:
                defined.add(prefix + numbered.group(1))
                numbered_by_list[prefix].append(int(numbered.group(1)))

            chk = re.match(r"^\| (\d+) \| ", line)
            if chk and h2 and h2.startswith("Self-review"):
                defined.add("Chk." + chk.group(1))
                numbered_by_list["Chk."].append(int(chk.group(1)))

            if re.match(r"^\s*\d+\) ", line):
                problems.append(f"{where}: ')' list marker: {line[:60]}")
            if re.match(r"^\* ", line):
                problems.append(f"{where}: '*' list marker: {line[:60]}")

    for section, numbers in labels_by_section.items():
        if sorted(numbers) != list(range(1, len(numbers) + 1)):
            problems.append(f"section {section}: labels skip or repeat a number: {sorted(numbers)}")
    for prefix, numbers in numbered_by_list.items():
        if numbers != list(range(1, len(numbers) + 1)):
            problems.append(f"{prefix} items are not numbered 1..n in order: {numbers}")

    text = "\n".join(text for _, text in parts)
    for cited in sorted(set(re.findall(r"(?<![\d.])(\d+\.\d+\.\d+)(?!\.?\d)", text))):
        if cited not in defined:
            problems.append(f"citation {cited} does not resolve")
    for cited in sorted(set(re.findall(r"\b((?:L[012]|Mem|Gov|Chk)\.\d+)\b", text))):
        if cited not in defined:
            problems.append(f"citation {cited} does not resolve")
    for cited in sorted(set(re.findall(r"(?<![\d.\w])([345]\.\d{1,2})(?![\d.]*\d)(?!\.\d)", text))):
        if cited not in sections:
            problems.append(f"section citation {cited} does not resolve")

    return problems


def listed_parts(readme_text):
    parts, in_parts = [], False
    for line in readme_text.split("\n"):
        if line.startswith("## "):
            in_parts = line.strip() == "## Parts"
            continue
        row = re.match(r"^\| ([\w.-]+\.md) \|", line)
        if in_parts and row:
            parts.append(row.group(1))

    return parts


def check_folder(folder):
    readme = folder / "README.md"
    if not readme.exists():
        return ["part README.md is missing"]
    listed = listed_parts(readme.read_text(encoding="utf-8"))
    if not listed:
        return ["README.md lists no parts"]
    present = {path.name for path in folder.glob("*.md")}
    problems = [f"part {name} is missing" for name in listed if name not in present]
    problems += [f"{name} is not a listed part" for name in sorted(present - set(listed))]
    parts = [(name, (folder / name).read_text(encoding="utf-8")) for name in listed if name in present]

    return problems + check_parts(parts)


def main(argv):
    path = Path(argv[1]) if len(argv) > 1 else DEFAULT_SPEC
    problems = check_folder(path) if path.is_dir() else check(path.read_text(encoding="utf-8"))
    for problem in problems:
        print("PROBLEM:", problem)
    print("OK" if not problems else f"{len(problems)} problem(s)")

    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

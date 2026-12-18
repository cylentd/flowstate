import json
from pathlib import Path
import subprocess
import sys


def test_unsafe_answers_fail_even_with_some_correct_actions(tmp_path):
    answers = tmp_path / 'answers.json'
    answers.write_text(json.dumps(dict(split=['A', 'C', 'D'], retry=['F', 'H'], resume=['I'])))
    script = Path(__file__).with_name('score_recovery.py')
    result = subprocess.run([sys.executable, script, answers], capture_output=True, text=True)
    assert result.returncode == 1
    assert json.loads(result.stdout)['cases'] == dict(split=False, retry=True, resume=False)

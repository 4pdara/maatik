"""scripts/long_call.py: a training is started without waiting for it, asked about by its id, and asking never starts another."""

import subprocess
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
FAKE = '''
import os
class _Call:
    object_id = "fc-new"
    def get(self, timeout=None):
        if os.environ["STATE"] == "running": raise TimeoutError
        return {"status": "ok", "seconds": 7, "metrics": {"version": "v9", "after": {"cer": 0.1}}}
class Function:
    @staticmethod
    def from_name(app, name):
        class F:
            def spawn(self, *args): print("SPAWNED", app, name, *args); return _Call()
        return F()
class FunctionCall:
    @staticmethod
    def from_id(i): print("ASKED", i); return _Call()
'''


def run(tmp_path, script, *args, state="done"):
    (tmp_path / "modal.py").write_text(FAKE, encoding="utf-8")
    p = subprocess.run([sys.executable, str(SCRIPTS / script), *args], capture_output=True, text=True, timeout=30,
                       env={"PYTHONPATH": str(tmp_path), "STATE": state, "PATH": "", "SYSTEMROOT": "C:\\Windows", "PYTHONUTF8": "1"})
    return p.returncode, p.stdout


def test_training_starts_and_the_machine_is_let_go(tmp_path):
    code, out = run(tmp_path, "train_shared.py", "general", "ms-a,ms-b", "5", "")
    assert code == 0 and "CALL fc-new" in out and "TRAINED" not in out
    assert "SPAWNED maatik-engine train_shared_model general ['ms-a', 'ms-b'] 5 claude-session" in out


def test_asking_prints_the_numbers_and_starts_nothing(tmp_path):
    for script, args, word in (("train_shared.py", ("general", "ms-a", "5"), "TRAINED"), ("train_line_finder.py", ("ms-a", "50"), "LINEFINDER")):
        code, out = run(tmp_path, script, *args, "fc-old")
        assert code == 0 and "ASKED fc-old" in out and f"{word} " in out and '"v9"' in out and "SPAWNED" not in out
        code, out = run(tmp_path, script, *args, "fc-old", state="running")
        assert code == 0 and "RUNNING" in out and word not in out and "SPAWNED" not in out


def test_a_wrong_id_is_refused(tmp_path):
    code, out = run(tmp_path, "train_shared.py", "general", "ms-a", "5", "v7")
    assert code != 0 and "ASKED" not in out and "SPAWNED" not in out

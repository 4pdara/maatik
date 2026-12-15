"""Run the deployed experiment_complete_letters (engine/modal_app.py): numbers only."""
import json
import sys

import modal

if __name__ == "__main__":
    fn = modal.Function.from_name("maatik-engine", "experiment_complete_letters")
    print("LETTERS " + json.dumps(fn.remote(int(sys.argv[1]) if len(sys.argv) > 1 else 12, len(sys.argv) > 2 and sys.argv[2] == "strict"), ensure_ascii=False))

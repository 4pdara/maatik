"""Cancel running Modal function calls by id (e.g. doubt jobs that run far longer than they
should, to keep within the credit, CLAUDE.md rule 2).

    modal run engine/scripts/cancel_calls.py --ids fc-...,fc-...
"""

import modal

app = modal.App("maatik-cancel-calls")


@app.local_entrypoint()
def main(ids: str):
    for i in [x for x in ids.split(",") if x.strip()]:
        try:
            modal.FunctionCall.from_id(i.strip()).cancel()
            print("CANCELLED", i)
        except Exception as e:  # noqa: BLE001
            print("FAILED", i, type(e).__name__, str(e)[:200])

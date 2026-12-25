"""A long run on the deployed engine, without a GitHub machine that waits for it: GitHub counts
the waiting minutes, and the run goes on in Modal by itself.

start_or_ask(function, args, call) with no `call`: starts the run, prints its id ("CALL fc-...")
and returns None. With the id of a run started before: its result, or None while it still runs.
Modal keeps a result for 7 days."""

import sys


def start_or_ask(function: str, args: tuple, call: str = "") -> dict | None:
    import modal

    if not call:
        started = modal.Function.from_name("maatik-engine", function).spawn(*args)
        print(f"CALL {started.object_id}\nStarted. It goes on by itself; run this again with this id for the result.")
        return None
    if not call.startswith("fc-"):
        sys.exit(f"not a call id: {call}")
    try:
        return modal.FunctionCall.from_id(call).get(timeout=5)
    except TimeoutError:
        print("RUNNING still running, ask again later")
        return None

from pathlib import Path
from tempfile import TemporaryDirectory
from ghoststar import Ghoststar, RecordedFailure

def agent(box, payment):
    try:
        return box.call("refund", {"amount_cents": 5000}, payment)
    except RecordedFailure:
        return {"status": "manual_review"}

def tripwire():
    raise AssertionError("Unexpected live execution")

if __name__ == "__main__":
    with TemporaryDirectory() as d:
        trace = Path(d) / "incident.jsonl"
        with Ghoststar(trace, "record") as box:
            print("record:", agent(box, lambda: {"status": "refunded"}))
        with Ghoststar(trace, "replay") as box:
            print("replay:", agent(box, tripwire))
        with Ghoststar(trace, "replay", faults=[{"seq": 0, "error": "Timeout"}]) as box:
            print("fault:", agent(box, tripwire))

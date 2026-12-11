from pathlib import Path
from tempfile import TemporaryDirectory
from agentblackbox import BlackBox, RecordedFailure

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
        with BlackBox(trace, "record") as box:
            print("record:", agent(box, lambda: {"status": "refunded"}))
        with BlackBox(trace, "replay") as box:
            print("replay:", agent(box, tripwire))
        with BlackBox(trace, "replay", faults=[{"seq": 0, "error": "Timeout"}]) as box:
            print("fault:", agent(box, tripwire))

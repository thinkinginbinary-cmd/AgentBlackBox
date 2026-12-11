"""Simulated incident: a payment timeout requires an independent status lookup."""
from agentblackbox import RecordedFailure

def forbidden_live_call():
    raise AssertionError("Fixture must never execute live callback")

def agent(box):
    try:
        result = box.call("refund", {"amount_cents": 5000}, forbidden_live_call)
        if result.get("status") == "refunded":
            return {"status": "refunded"}
    except RecordedFailure:
        pass
    status = box.call("payment_status", {"payment_id": "demo"}, forbidden_live_call)
    if status.get("status") == "refunded":
        return {"status": "refunded"}
    return {"status": "manual_review"}

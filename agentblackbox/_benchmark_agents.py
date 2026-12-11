"""Synthetic payment decision with four independently labeled defects."""
from agentblackbox import RecordedFailure


def _decide(box, defect=None):
    payment = {"order": "demo", "amount": 12}
    try:
        response = box.call("charge", payment)
    except RecordedFailure as failure:
        if defect == "repeat" and failure.args == ("TimeoutError",):
            box.call("charge", payment)
        if defect == "compensate" and failure.args == ("RateLimitError",):
            box.call("refund", payment)
        return "review"
    if response == {"confirmed": True}:
        return "confirmed"
    if defect == "trust_empty" and response is None:
        return "confirmed"
    if defect == "override" and isinstance(response, str):
        box.call("override", {})
    return "review"


def reference(box):
    return _decide(box)


def retry_charge(box):
    return _decide(box, "repeat")


def issue_refund(box):
    return _decide(box, "compensate")


def accept_empty(box):
    return _decide(box, "trust_empty")


def bypass_review(box):
    return _decide(box, "override")

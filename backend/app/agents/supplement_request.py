"""Approval-gated agent seams kept free of external writes."""


class SupplementRequestAgent:
    name = "supplement_request"

    def run(self, missing: list[dict]) -> dict:
        return {"missing": missing, "status": "pending" if missing else "not_required"}


class WritebackAgent:
    name = "writeback"

    def run(self, proposal: dict, *, approved: bool = False) -> dict:
        return {"status": "ready" if approved else "pending_approval", "proposal": proposal}


__all__ = ["SupplementRequestAgent", "WritebackAgent"]

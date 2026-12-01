from pydantic import BaseModel


class IssuesSynced(BaseModel):
    """108 AC14, Q4: `skipped` is every listed issue that is neither new nor updated."""
    new: int
    updated: int
    skipped: int


class PlaneSyncBody(BaseModel):
    """128 Q5: optional; a missing body or `{}` is `auto: false`, Settings' Sync now, which always pulls."""
    auto: bool = False


class PlaneSynced(IssuesSynced):
    """128 Q4: every Plane 200 carries `throttled`; GitHub's reply (108) stays as it is."""
    throttled: bool = False

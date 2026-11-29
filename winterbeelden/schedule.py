"""Candidate capture times for each configured webcam."""

from datetime import datetime, timedelta

from winterbeelden.constants import MINUTE_ATTEMPTS


def candidate_datetimes(
    anchor: datetime,
    attempts: int = MINUTE_ATTEMPTS,
    step: int = 1,
) -> list[datetime]:
    if attempts < 1:
        raise ValueError("attempts must be a positive integer")
    if step < 1:
        raise ValueError("step must be a positive integer")
    return [
        anchor + timedelta(minutes=offset)
        for offset in range(0, attempts, step)
    ]

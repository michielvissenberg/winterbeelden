import unittest
from datetime import datetime, timedelta

from winterbeelden.constants import MINUTE_ATTEMPTS
from winterbeelden.schedule import candidate_datetimes


class ScheduleTests(unittest.TestCase):
    def test_candidate_times_cover_ten_minutes_and_roll_over_date(self) -> None:
        candidates = candidate_datetimes(datetime(2026, 11, 27, 23, 58))

        self.assertEqual(len(candidates), MINUTE_ATTEMPTS)
        self.assertEqual(candidates[0], datetime(2026, 11, 27, 23, 58))
        self.assertEqual(
            candidates[-1],
            datetime(2026, 11, 27, 23, 58)
            + timedelta(minutes=MINUTE_ATTEMPTS - 1),
        )

    def test_candidate_times_are_consecutive_and_include_anchor(self) -> None:
        anchor = datetime(2026, 1, 1, 10, 0)

        self.assertEqual(
            candidate_datetimes(anchor),
            [
                datetime(2026, 1, 1, 10, minute)
                for minute in range(MINUTE_ATTEMPTS)
            ],
        )

    def test_candidate_times_support_60_minutes(self) -> None:
        anchor = datetime(2026, 1, 1, 10, 0)

        candidates = candidate_datetimes(anchor, attempts=60)

        self.assertEqual(len(candidates), 60)
        self.assertEqual(candidates[0], anchor)
        self.assertEqual(candidates[-1], datetime(2026, 1, 1, 10, 59))

    def test_candidate_times_honor_step(self) -> None:
        anchor = datetime(2026, 1, 1, 10, 0)

        candidates = candidate_datetimes(anchor, attempts=60, step=15)

        self.assertEqual(
            candidates,
            [
                datetime(2026, 1, 1, 10, 0),
                datetime(2026, 1, 1, 10, 15),
                datetime(2026, 1, 1, 10, 30),
                datetime(2026, 1, 1, 10, 45),
            ],
        )

    def test_candidate_times_reject_non_positive_attempt_counts(self) -> None:
        with self.assertRaisesRegex(ValueError, "positive"):
            candidate_datetimes(datetime(2026, 1, 1, 10, 0), attempts=0)
        with self.assertRaisesRegex(ValueError, "positive"):
            candidate_datetimes(datetime(2026, 1, 1, 10, 0), step=0)


if __name__ == "__main__":
    unittest.main()

from datetime import date

import pytest

from engine.platforms import require_automated_publisher
from engine.publishing import evenly_spaced_schedule_days


def test_ten_posts_spread_across_one_month_without_duplicate_days() -> None:
    slots = evenly_spaced_schedule_days(date(2027, 1, 1), date(2027, 1, 30), 10)
    assert len(slots) == 10
    assert len(set(slots)) == 10
    assert slots[0] == date(2027, 1, 1)
    assert slots[-1] == date(2027, 1, 30)
    gaps = [(right - left).days for left, right in zip(slots, slots[1:])]
    assert max(gaps) - min(gaps) <= 1


def test_schedule_rejects_invalid_and_overfull_ranges() -> None:
    with pytest.raises(ValueError):
        evenly_spaced_schedule_days(date(2027, 2, 2), date(2027, 2, 1), 1)
    with pytest.raises(ValueError):
        evenly_spaced_schedule_days(date(2027, 2, 1), date(2027, 2, 3), 4)


def test_only_facebook_page_publisher_is_enabled() -> None:
    assert require_automated_publisher("facebook_page").automated_publishing is True
    with pytest.raises(ValueError, match="audit"):
        require_automated_publisher("tiktok")
    with pytest.raises(ValueError, match="cookie"):
        require_automated_publisher("facebook_personal")

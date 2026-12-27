"""SerpAPI quota budget manager (default 250 calls/month, ~8 calls/day)."""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Dict, Optional

from .db import FlightDatabase


@dataclass
class QuotaStatus:
    monthly_limit: int
    daily_limit: int
    monthly_used: int
    daily_used: int
    monthly_remaining: int
    daily_remaining: int
    effective_run_budget: int
    recommended_daily_pace: int

    def to_dict(self) -> Dict[str, int]:
        return {
            "monthly_limit": self.monthly_limit,
            "daily_limit": self.daily_limit,
            "monthly_used": self.monthly_used,
            "daily_used": self.daily_used,
            "monthly_remaining": self.monthly_remaining,
            "daily_remaining": self.daily_remaining,
            "effective_run_budget": self.effective_run_budget,
            "recommended_daily_pace": self.recommended_daily_pace,
        }


class QuotaManager:
    """Enforces monthly and daily SerpAPI call budgets."""

    def __init__(
        self,
        db: FlightDatabase,
        *,
        monthly_limit: int = 250,
        daily_limit: int = 8,
        reserve_buffer: int = 6,
    ) -> None:
        self.db = db
        self.monthly_limit = max(0, int(monthly_limit))
        self.daily_limit = max(0, int(daily_limit))
        self.reserve_buffer = max(0, int(reserve_buffer))

    def status(self, when: Optional[datetime] = None) -> QuotaStatus:
        now = when or datetime.now(timezone.utc)
        counts = self.db.get_api_usage_counts(when=now)
        m_used = counts["monthly_used"]
        d_used = counts["daily_used"]

        m_rem = max(0, self.monthly_limit - m_used)
        d_rem = max(0, self.daily_limit - d_used)

        days_in_month = calendar.monthrange(now.year, now.month)[1]
        days_left = max(1, days_in_month - now.day + 1)
        usable_monthly = max(0, m_rem - self.reserve_buffer)
        recommended_pace = (
            min(self.daily_limit, max(1, usable_monthly // days_left)) if usable_monthly > 0 else 0
        )

        # Scheduled runs respect both daily cap and monthly reserve buffer;
        # emergency/manual calls can pass bypass_reserve=True to dip into reserve_buffer.
        effective = min(d_rem, usable_monthly)

        return QuotaStatus(
            monthly_limit=self.monthly_limit,
            daily_limit=self.daily_limit,
            monthly_used=m_used,
            daily_used=d_used,
            monthly_remaining=m_rem,
            daily_remaining=d_rem,
            effective_run_budget=max(0, effective),
            recommended_daily_pace=recommended_pace,
        )

    def can_spend(self, calls: int = 1, *, bypass_reserve: bool = False, when: Optional[datetime] = None) -> bool:
        st = self.status(when=when)
        if bypass_reserve:
            return st.monthly_remaining >= calls and st.daily_remaining >= calls
        return st.effective_run_budget >= calls

    def record(
        self,
        *,
        engine: str,
        task_id: str = "",
        status_code: int = 200,
        success: bool = True,
        notes: str = "",
        when: Optional[datetime] = None,
    ) -> None:
        self.db.record_api_call(
            engine=engine,
            task_id=task_id,
            status_code=status_code,
            success=success,
            notes=notes,
            when=when,
        )

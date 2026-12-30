"""Timezone-aware IANA/DST validation, trigger compilation, and next-run calculation."""

from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.date import DateTrigger
from apscheduler.triggers.interval import IntervalTrigger
from pydantic import ValidationError

from app.core.constants import DSTResolutionPolicy, SchedulerErrorCode, TriggerType
from app.scheduling.exceptions import SchedulerError
from app.scheduling.schemas import (
    CronTriggerConfig,
    DateTriggerConfig,
    IntervalTriggerConfig,
    ScheduleUpcomingRunItem,
)
from app.utils.datetime_utils import utc_now

_CRON_FIELD_KEYS = ("minute", "hour", "day", "month", "day_of_week")


class TriggerManager:
    """Validate triggers, handle IANA/DST wall-clock edge cases, and build APScheduler triggers."""

    def __init__(self, *, min_interval_seconds: int = 60) -> None:
        self._min_interval_seconds = max(1, int(min_interval_seconds))

    @property
    def min_interval_seconds(self) -> int:
        return self._min_interval_seconds

    def validate_timezone(self, tz_name: str) -> ZoneInfo:
        """Validate an IANA timezone name strictly."""
        clean = (tz_name or "").strip()
        if not clean:
            raise SchedulerError(
                SchedulerErrorCode.INVALID_TIMEZONE,
                "Timezone identifier cannot be empty.",
            )
        try:
            return ZoneInfo(clean)
        except (ZoneInfoNotFoundError, KeyError, ValueError) as exc:
            raise SchedulerError(
                SchedulerErrorCode.INVALID_TIMEZONE,
                f"Invalid IANA timezone identifier '{clean}'.",
                details={"timezone": clean},
            ) from exc

    def _parse_iso_or_datetime(
        self,
        raw_value: datetime | str,
        *,
        field_name: str,
    ) -> datetime:
        if isinstance(raw_value, datetime):
            return raw_value
        if isinstance(raw_value, str):
            stripped = raw_value.strip()
            if not stripped:
                raise SchedulerError(
                    SchedulerErrorCode.INVALID_TRIGGER_CONFIGURATION,
                    f"Field '{field_name}' cannot be empty.",
                )
            try:
                return datetime.fromisoformat(stripped)
            except ValueError as exc:
                raise SchedulerError(
                    SchedulerErrorCode.INVALID_TRIGGER_CONFIGURATION,
                    f"Invalid ISO datetime format for '{field_name}': {stripped}",
                ) from exc
        raise SchedulerError(
            SchedulerErrorCode.INVALID_TRIGGER_CONFIGURATION,
            f"Unsupported datetime value for '{field_name}'.",
        )

    def resolve_local_datetime(
        self,
        raw_value: datetime | str,
        tz: ZoneInfo,
        dst_policy: DSTResolutionPolicy,
        *,
        field_name: str = "run_at",
    ) -> datetime | None:
        """Resolve an explicit aware or local naive datetime into UTC honoring DST policies."""
        dt = self._parse_iso_or_datetime(raw_value, field_name=field_name)
        if dt.tzinfo is not None:
            return dt.astimezone(UTC)

        # Evaluate naive wall-clock time against ZoneInfo for spring-forward gaps & fall-back folds.
        dt_fold0 = dt.replace(tzinfo=tz, fold=0)
        dt_fold1 = dt.replace(tzinfo=tz, fold=1)
        utc0 = dt_fold0.astimezone(UTC)
        utc1 = dt_fold1.astimezone(UTC)
        roundtrip0 = utc0.astimezone(tz).replace(tzinfo=None)
        roundtrip1 = utc1.astimezone(tz).replace(tzinfo=None)

        # 1. Nonexistent spring-forward gap
        if roundtrip0 != dt and roundtrip1 != dt:
            if dst_policy == DSTResolutionPolicy.RAISE:
                raise SchedulerError(
                    SchedulerErrorCode.NONEXISTENT_LOCAL_TIME,
                    f"Local datetime '{dt.isoformat()}' does not exist in timezone '{tz.key}' due to DST transition.",
                    details={"local_time": dt.isoformat(), "timezone": tz.key},
                )
            if dst_policy == DSTResolutionPolicy.SKIP:
                return None
            if dst_policy == DSTResolutionPolicy.LATER:
                probe = dt
                for _ in range(180):
                    probe += timedelta(minutes=1)
                    rt = probe.replace(tzinfo=tz, fold=0).astimezone(UTC).astimezone(tz)
                    if rt.replace(tzinfo=None) == probe:
                        return probe.replace(tzinfo=tz, fold=0).astimezone(UTC)
                return utc1
            # EARLIER -> step back to last valid moment before DST transition
            probe = dt
            for _ in range(180):
                probe -= timedelta(minutes=1)
                rt = probe.replace(tzinfo=tz, fold=0).astimezone(UTC).astimezone(tz)
                if rt.replace(tzinfo=None) == probe:
                    return probe.replace(tzinfo=tz, fold=0).astimezone(UTC)
            return utc0

        # 2. Ambiguous fall-back overlap (occurs twice)
        if utc0 != utc1:
            if dst_policy == DSTResolutionPolicy.RAISE:
                raise SchedulerError(
                    SchedulerErrorCode.AMBIGUOUS_LOCAL_TIME,
                    f"Local datetime '{dt.isoformat()}' occurs twice in timezone '{tz.key}' due to DST fallback.",
                    details={"local_time": dt.isoformat(), "timezone": tz.key},
                )
            if dst_policy == DSTResolutionPolicy.SKIP:
                return None
            if dst_policy == DSTResolutionPolicy.LATER:
                return utc1
            return utc0

        return utc0

    def normalize_and_build_trigger(
        self,
        *,
        trigger_type: TriggerType,
        trigger_configuration: dict[str, Any],
        timezone_name: str,
        dst_policy: DSTResolutionPolicy,
        now: datetime | None = None,
    ) -> tuple[DateTrigger | IntervalTrigger | CronTrigger, dict[str, Any], ZoneInfo]:
        """Validate trigger config strictly and return (APScheduler trigger, normalized config, ZoneInfo)."""
        tz = self.validate_timezone(timezone_name)
        ref_now = (now or utc_now()).astimezone(UTC)

        try:
            if trigger_type == TriggerType.DATE:
                parsed = DateTriggerConfig.model_validate(trigger_configuration)
                resolved_utc = self.resolve_local_datetime(
                    parsed.run_at,
                    tz,
                    dst_policy,
                    field_name="run_at",
                )
                if resolved_utc is None:
                    raise SchedulerError(
                        SchedulerErrorCode.NONEXISTENT_LOCAL_TIME,
                        "One-time run_at resolved to an invalid DST moment and was skipped by DST policy.",
                    )
                if resolved_utc <= ref_now - timedelta(seconds=1):
                    raise SchedulerError(
                        SchedulerErrorCode.INVALID_TRIGGER_CONFIGURATION,
                        "One-time scheduled execution time must be in the future.",
                        details={"run_at_utc": resolved_utc.isoformat()},
                    )
                trigger = DateTrigger(run_date=resolved_utc, timezone=tz)
                normalized = {"run_at": resolved_utc.isoformat()}
                return trigger, normalized, tz

            if trigger_type == TriggerType.INTERVAL:
                parsed = IntervalTriggerConfig.model_validate(trigger_configuration)
                total_seconds = (
                    parsed.seconds
                    + parsed.minutes * 60
                    + parsed.hours * 3600
                    + parsed.days * 86400
                )
                if total_seconds <= 0:
                    raise SchedulerError(
                        SchedulerErrorCode.INVALID_TRIGGER_CONFIGURATION,
                        "Interval trigger requires positive seconds, minutes, hours, or days.",
                    )
                if total_seconds < self._min_interval_seconds:
                    raise SchedulerError(
                        SchedulerErrorCode.FREQUENCY_LIMIT_EXCEEDED,
                        f"Interval of {total_seconds}s violates minimum interval policy ({self._min_interval_seconds}s).",
                        details={
                            "interval_seconds": total_seconds,
                            "min_interval_seconds": self._min_interval_seconds,
                        },
                    )
                start_utc = (
                    self.resolve_local_datetime(
                        parsed.start_date, tz, dst_policy, field_name="start_date"
                    )
                    if parsed.start_date is not None
                    else None
                )
                end_utc = (
                    self.resolve_local_datetime(
                        parsed.end_date, tz, dst_policy, field_name="end_date"
                    )
                    if parsed.end_date is not None
                    else None
                )
                if start_utc and end_utc and end_utc <= start_utc:
                    raise SchedulerError(
                        SchedulerErrorCode.INVALID_TRIGGER_CONFIGURATION,
                        "Interval end_date must be later than start_date.",
                    )
                trigger = IntervalTrigger(
                    seconds=parsed.seconds,
                    minutes=parsed.minutes,
                    hours=parsed.hours,
                    days=parsed.days,
                    start_date=start_utc,
                    end_date=end_utc,
                    timezone=tz,
                )
                normalized = {
                    "seconds": parsed.seconds,
                    "minutes": parsed.minutes,
                    "hours": parsed.hours,
                    "days": parsed.days,
                    "start_date": start_utc.isoformat() if start_utc else None,
                    "end_date": end_utc.isoformat() if end_utc else None,
                }
                return trigger, normalized, tz

            # CRON
            parsed = CronTriggerConfig.model_validate(trigger_configuration)
            start_utc = (
                self.resolve_local_datetime(
                    parsed.start_date, tz, dst_policy, field_name="start_date"
                )
                if parsed.start_date is not None
                else None
            )
            end_utc = (
                self.resolve_local_datetime(
                    parsed.end_date, tz, dst_policy, field_name="end_date"
                )
                if parsed.end_date is not None
                else None
            )
            if start_utc and end_utc and end_utc <= start_utc:
                raise SchedulerError(
                    SchedulerErrorCode.INVALID_TRIGGER_CONFIGURATION,
                    "Cron end_date must be later than start_date.",
                )

            if parsed.cron_expression:
                try:
                    trigger = CronTrigger.from_crontab(parsed.cron_expression.strip(), timezone=tz)
                except ValueError as exc:
                    raise SchedulerError(
                        SchedulerErrorCode.INVALID_CRON_EXPRESSION,
                        f"Invalid cron expression '{parsed.cron_expression}': {exc}",
                    ) from exc
                if start_utc is not None:
                    trigger.start_date = start_utc
                if end_utc is not None:
                    trigger.end_date = end_utc
                normalized = {
                    "cron_expression": parsed.cron_expression.strip(),
                    "start_date": start_utc.isoformat() if start_utc else None,
                    "end_date": end_utc.isoformat() if end_utc else None,
                }
            else:
                field_kwargs = {
                    k: getattr(parsed, k).strip()
                    for k in _CRON_FIELD_KEYS
                    if getattr(parsed, k) is not None
                }
                if not field_kwargs:
                    raise SchedulerError(
                        SchedulerErrorCode.INVALID_CRON_EXPRESSION,
                        "Cron trigger requires 'cron_expression' or at least one cron field.",
                    )
                try:
                    trigger = CronTrigger(
                        timezone=tz,
                        start_date=start_utc,
                        end_date=end_utc,
                        **field_kwargs,
                    )
                except (ValueError, KeyError) as exc:
                    raise SchedulerError(
                        SchedulerErrorCode.INVALID_CRON_EXPRESSION,
                        f"Invalid cron fields: {exc}",
                    ) from exc
                normalized = {
                    **field_kwargs,
                    "start_date": start_utc.isoformat() if start_utc else None,
                    "end_date": end_utc.isoformat() if end_utc else None,
                }

            # Verify cron cadence complies with max frequency limit
            upcoming = self.compute_upcoming_runs(
                trigger,
                tz=tz,
                dst_policy=dst_policy,
                after=ref_now,
                count=2,
            )
            if len(upcoming) == 2:
                delta = (upcoming[1] - upcoming[0]).total_seconds()
                if delta < self._min_interval_seconds:
                    raise SchedulerError(
                        SchedulerErrorCode.FREQUENCY_LIMIT_EXCEEDED,
                        f"Cron schedule fires every {int(delta)}s, below minimum permitted interval ({self._min_interval_seconds}s).",
                        details={"min_interval_seconds": self._min_interval_seconds},
                    )
            return trigger, normalized, tz

        except ValidationError as exc:
            raise SchedulerError(
                SchedulerErrorCode.INVALID_TRIGGER_CONFIGURATION,
                f"Invalid trigger configuration for '{trigger_type.value}': {exc.errors()[0].get('msg', 'invalid field')}",
            ) from exc

    def compute_upcoming_runs(
        self,
        trigger: DateTrigger | IntervalTrigger | CronTrigger,
        *,
        tz: ZoneInfo,
        dst_policy: DSTResolutionPolicy,
        after: datetime | None = None,
        count: int = 5,
    ) -> list[datetime]:
        """Compute next N UTC execution times deterministically handling DST transitions."""
        cursor = (after or utc_now()).astimezone(UTC)
        results: list[datetime] = []
        seen_wall_clocks: dict[tuple[int, int, int, int, int], datetime] = {}
        prev_fire: datetime | None = None

        max_iterations = max(count * 4, 20)
        for _ in range(max_iterations):
            if len(results) >= count:
                break
            nxt = trigger.get_next_fire_time(prev_fire, cursor)
            if nxt is None:
                break
            nxt_utc = nxt.astimezone(UTC)
            local_dt = nxt_utc.astimezone(tz)
            wall_key = (local_dt.year, local_dt.month, local_dt.day, local_dt.hour, local_dt.minute)

            # Enforce deterministic handling when fall-back DST causes identical wall-clock twice
            if isinstance(trigger, CronTrigger) and wall_key in seen_wall_clocks:
                if dst_policy in {DSTResolutionPolicy.EARLIER, DSTResolutionPolicy.SKIP}:
                    prev_fire = nxt
                    cursor = nxt_utc + timedelta(seconds=1)
                    continue
                if dst_policy == DSTResolutionPolicy.LATER and results:
                    results[-1] = nxt_utc
                    prev_fire = nxt
                    cursor = nxt_utc + timedelta(seconds=1)
                    continue
                if dst_policy == DSTResolutionPolicy.RAISE:
                    raise SchedulerError(
                        SchedulerErrorCode.AMBIGUOUS_LOCAL_TIME,
                        f"Cron occurrence '{local_dt.isoformat()}' is ambiguous during DST fall-back.",
                    )

            seen_wall_clocks[wall_key] = nxt_utc
            results.append(nxt_utc)
            prev_fire = nxt
            cursor = nxt_utc + timedelta(seconds=1)
            if isinstance(trigger, DateTrigger):
                break

        return results

    def format_local(self, utc_dt: datetime | None, tz: ZoneInfo) -> str | None:
        if utc_dt is None:
            return None
        aware = utc_dt if utc_dt.tzinfo is not None else utc_dt.replace(tzinfo=UTC)
        return aware.astimezone(tz).isoformat()

    def build_upcoming_items(
        self,
        utc_times: list[datetime],
        tz: ZoneInfo,
    ) -> list[ScheduleUpcomingRunItem]:
        return [
            ScheduleUpcomingRunItem(
                utc_time=dt.astimezone(UTC),
                local_time=dt.astimezone(tz).isoformat(),
                timezone=tz.key,
            )
            for dt in utc_times
        ]

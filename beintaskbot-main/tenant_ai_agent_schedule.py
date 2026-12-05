"""Small, deterministic schedule helpers shared by AI send paths.

``days`` describes the day on which a shift starts.  This matters for an
overnight shift: a Monday 22:00--06:00 shift is still open on Tuesday at
02:00, even when Tuesday itself is not selected.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo


def windows(schedule):
    """Preserve the legacy single-window wire format alongside weekly windows."""
    return schedule['windows'] if 'windows' in schedule else [schedule]


def _minute(value):
    h,m=map(int,value.split(':'))
    return h*60+m


def _values(schedule):
    if not isinstance(schedule,dict) or not schedule:
        return None
    zone=ZoneInfo(str(schedule.get('timezone') or 'Asia/Baku'))
    shifts={int(day):(_minute(window.get('start') or '00:00'),
                      _minute(window.get('end') or '23:59'))
            for window in windows(schedule) for day in (window.get('days') or range(7))}
    return zone,shifts


def _is_open(shifts, day, minute):
    today=shifts.get(day)
    if today and today[0]<=minute and (today[1]<=today[0] or minute<today[1]):
        return True
    previous=shifts.get((day-1)%7)
    return bool(previous and previous[1]<=previous[0] and minute<previous[1])


def is_open(schedule: dict, *, now: datetime | None = None) -> bool:
    """Use the current day's start and the previous day's overnight tail."""
    values=_values(schedule)
    if values is None:
        return True
    zone,shifts=values
    local=(now or datetime.now(timezone.utc)).astimezone(zone)
    return _is_open(shifts,local.weekday(),local.hour*60+local.minute)


def next_open(schedule: dict, *, now: datetime | None = None) -> datetime | None:
    """Next shift start in UTC, or None if work is admitted now."""
    values=_values(schedule)
    if values is None:
        return None
    zone,shifts=values
    current=(now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    local=current.astimezone(zone)
    if _is_open(shifts,local.weekday(),local.hour*60+local.minute):
        return None
    # A rollback can reopen today's window (or the previous start day's
    # overnight tail) even if its first UTC start is already behind us.
    tomorrow=local+timedelta(days=1)
    if (tomorrow.utcoffset() is not None and local.utcoffset() is not None
            and tomorrow.utcoffset()<local.utcoffset()):
        for offset in range(1,181):
            candidate=current.replace(second=0,microsecond=0)+timedelta(minutes=offset)
            wall=candidate.astimezone(zone)
            if _is_open(shifts,wall.weekday(),wall.hour*60+wall.minute):
                return candidate
    for offset in range(9):
        day=local.date()+timedelta(days=offset)
        shift=shifts.get(day.weekday())
        if not shift:
            continue
        start,end=shift
        # On a DST gap, find the first real minute of this local shift. On
        # a repeated hour, test both folds against the actual UTC clock.
        for minute in range(start,end if end>start else 1440):
            naive=datetime(day.year,day.month,day.day,minute//60,minute%60)
            candidates={naive.replace(tzinfo=zone,fold=fold).astimezone(timezone.utc) for fold in (0,1)}
            valid=sorted(value for value in candidates if value.astimezone(zone).replace(tzinfo=None)==naive)
            if valid:
                upcoming=[value for value in valid if value>current]
                if upcoming:
                    return upcoming[0]
                break
    return None


def overlaps(left,right,*,now=None):
    """Compare UTC intervals across the next 400 days, including DST and overnight shifts.

    Runtime admission independently rejects ambiguous current winners; future timezone
    rule changes never grant a second sender.
    """
    if not left or not right: return True
    start=(now or datetime.now(timezone.utc)).date()-timedelta(days=1)
    def intervals(schedule):
        zone,shifts=_values(schedule)
        rows=[]
        for offset in range(402):
            day=start+timedelta(days=offset)
            if day.weekday() not in shifts: continue
            begin,end=shifts[day.weekday()]
            stop=day+timedelta(days=int(end<=begin))
            # Both folds: a repeated clock hour must never hide an overlap.
            starts=[datetime(day.year,day.month,day.day,begin//60,begin%60,tzinfo=zone,fold=f).astimezone(timezone.utc) for f in (0,1)]
            ends=[datetime(stop.year,stop.month,stop.day,end//60,end%60,tzinfo=zone,fold=f).astimezone(timezone.utc) for f in (0,1)]
            rows.append((min(starts),max(ends)))
        return sorted(rows)
    a,b=intervals(left),intervals(right);i=j=0
    while i<len(a) and j<len(b):
        if max(a[i][0],b[j][0])<min(a[i][1],b[j][1]): return True
        if a[i][1]<=b[j][1]: i+=1
        else: j+=1
    return False


def current_candidates(agents,*,now=None):
    """Only change overlapping scopes; retain legacy single-agent deferral.

    Conflicting simultaneous winners fail closed. Disjoint scopes retain their
    existing CRM verification and outside-schedule handling.
    """
    from tenant_ai_agents_store import _scopes_overlap
    result=[]
    for agent in agents:
        peers=[other for other in agents if str(other['id'])!=str(agent['id']) and _scopes_overlap(agent.get('scopes'),other.get('scopes'))]
        if not peers or (is_open(agent.get('schedule') or {},now=now) and not any(is_open(other.get('schedule') or {},now=now) for other in peers)):
            result.append(agent)
    return result

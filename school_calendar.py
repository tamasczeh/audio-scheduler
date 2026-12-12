"""School-year calendar: decides what plays on a given day.

Order of the rules (the first one that applies wins):
  1. "Mute everything" switch                      (handled by the scheduler)
  2. one-off schedules always play                  (handled by the scheduler)
  3. a calendar entry for the day: holiday / Saturday workday / other list
  4. outside every school year: nothing plays
  5. otherwise the active (default) list, by the real weekday
If no school year is set at all, the calendar is off and every day is normal.
"""
from datetime import date, datetime, timedelta

from models import db, SchoolYear, CalendarEntry, ScheduleList, AppSetting

KINDS = ('holiday', 'workday', 'other_list')
PLAY_ANYWAY_KEY = 'play_anyway_date'


def parse_date(text):
    return datetime.strptime(text, '%Y-%m-%d').date()


# ---------------------------------------------------------------- holidays
def easter_sunday(year):
    """Gregorian Easter Sunday (anonymous algorithm)."""
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = ((h + l - 7 * m + 114) % 31) + 1
    return date(year, month, day)


def hungarian_public_holidays(year):
    """Statutory public holidays in Hungary (Munka Törvénykönyve 102. §).
    Moved working days ("áthelyezett munkanap") change every year and are not
    included: they are entered by hand."""
    easter = easter_sunday(year)
    days = [
        (date(year, 1, 1), 'Újév'),
        (date(year, 3, 15), 'Nemzeti ünnep (március 15.)'),
        (easter - timedelta(days=2), 'Nagypéntek'),
        (easter + timedelta(days=1), 'Húsvéthétfő'),
        (date(year, 5, 1), 'A munka ünnepe'),
        (easter + timedelta(days=50), 'Pünkösdhétfő'),
        (date(year, 8, 20), 'Államalapítás ünnepe'),
        (date(year, 10, 23), 'Nemzeti ünnep (október 23.)'),
        (date(year, 11, 1), 'Mindenszentek'),
        (date(year, 12, 24), 'Szenteste'),
        (date(year, 12, 25), 'Karácsony'),
        (date(year, 12, 26), 'Karácsony'),
    ]
    return sorted(days)


def add_public_holidays(start, end):
    """Add the public holidays between start and end (dates) as holiday
    entries (marked auto). Already existing ones are not duplicated.
    Weekend days are skipped: nothing plays then anyway."""
    added = 0
    for year in range(start.year, end.year + 1):
        for day, name in hungarian_public_holidays(year):
            if not (start <= day <= end) or day.weekday() >= 5:
                continue
            iso = day.isoformat()
            exists = CalendarEntry.query.filter_by(kind='holiday', start_date=iso, end_date=iso).first()
            if exists:
                continue
            db.session.add(CalendarEntry(kind='holiday', start_date=iso, end_date=iso,
                                         note=name, auto=True))
            added += 1
    db.session.commit()
    return added


# ---------------------------------------------------------------- settings
def _get_setting(key):
    row = db.session.get(AppSetting, key)
    return row.value if row and row.value else ''


def _set_setting(key, value):
    row = db.session.get(AppSetting, key)
    if row is None:
        row = AppSetting(key=key)
        db.session.add(row)
    row.value = value
    db.session.commit()


def play_anyway_today():
    """True if "Play today anyway" was pressed today (resets at midnight)."""
    return _get_setting(PLAY_ANYWAY_KEY) == date.today().isoformat()


def set_play_anyway(on):
    _set_setting(PLAY_ANYWAY_KEY, date.today().isoformat() if on else '')


# ---------------------------------------------------------------- day plan
def _entry_for(day_iso, entries):
    """The entry that applies to a day: the shortest range wins (a single
    day inside a long holiday overrides it); on a tie holiday first."""
    matching = [e for e in entries if e.start_date <= day_iso <= e.end_date]
    if not matching:
        return None
    order = {'holiday': 0, 'other_list': 1, 'workday': 2}

    def key(e):
        length = (parse_date(e.end_date) - parse_date(e.start_date)).days
        return (length, order.get(e.kind, 9), -e.id)
    return sorted(matching, key=key)[0]


def day_plan(day, years=None, entries=None, lists=None, active_list=None, play_anyway=None):
    """What plays on `day` (a date).

    Returns a dict:
      silent   - True if nothing (except one-off schedules) plays
      list_id  - schedule list to use (None if silent)
      weekday  - the weekday whose schedules play (0 = Monday)
      reason   - 'normal' | 'holiday' | 'workday' | 'other_list' | 'outside_year' | 'no_list'
      note     - text of the calendar entry, if any
      entry_id - id of the calendar entry, if any
      overridden - True if "play today anyway" turned a silent day into a normal one
    """
    if years is None:
        years = SchoolYear.query.all()
    if entries is None:
        entries = CalendarEntry.query.all()
    if lists is None:
        lists = {l.id: l for l in ScheduleList.query.all()}
    if active_list is None:
        active_list = next((l for l in lists.values() if l.is_active), None)
    iso = day.isoformat()
    plan = {'silent': False, 'list_id': active_list.id if active_list else None,
            'weekday': day.weekday(), 'reason': 'normal', 'note': '', 'entry_id': None,
            'overridden': False, 'calendar_on': bool(years)}

    if years:  # the calendar is used only when a school year is set
        entry = _entry_for(iso, entries)
        if entry:
            plan['note'] = entry.note or ''
            plan['entry_id'] = entry.id
            plan['reason'] = entry.kind
            if entry.kind == 'holiday':
                plan['silent'] = True
            elif entry.kind == 'workday':
                plan['weekday'] = entry.weekday if entry.weekday in range(5) else 0
            elif entry.kind == 'other_list':
                if entry.list_id in lists:
                    plan['list_id'] = entry.list_id
                    plan['list_name'] = lists[entry.list_id].name
                # a weekend day with another list plays like a Monday
                if day.weekday() >= 5:
                    plan['weekday'] = 0
        elif not any(y.start_date <= iso <= y.end_date for y in years):
            plan['silent'] = True
            plan['reason'] = 'outside_year'

    if plan['silent']:
        if play_anyway is None:
            play_anyway = play_anyway_today()
        if day == date.today() and play_anyway:
            plan.update(silent=False, overridden=True, weekday=day.weekday(),
                        list_id=active_list.id if active_list else None)
    if not plan['silent'] and plan['list_id'] is None:
        plan['silent'] = True
        plan['reason'] = 'no_list'
    if plan['list_id'] in lists and 'list_name' not in plan:
        plan['list_name'] = lists[plan['list_id']].name
    return plan


def year_warning(today=None):
    """A warning when the calendar is used but no school year follows soon:
    'ending' (the last school year ends within 30 days) or 'none' (today is
    after the last school year). Empty if all is fine or the calendar is off."""
    today = today or date.today()
    years = SchoolYear.query.all()
    if not years:
        return ''
    last_end = max(parse_date(y.end_date) for y in years)
    if today > last_end:
        return 'none'
    if (last_end - today).days <= 30:
        return 'ending'
    return ''

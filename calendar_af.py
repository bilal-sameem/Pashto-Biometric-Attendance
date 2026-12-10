"""Afghan Solar Hijri helpers. Storage stays Gregorian ISO; Solar is for input/display."""
import re
from datetime import date, datetime

import jdatetime

import clock

MONTHS = ['حمل', 'ثور', 'جوزا', 'سرطان', 'اسد', 'سنبله',
          'میزان', 'عقرب', 'قوس', 'جدی', 'دلو', 'حوت']
# Indexed by Python's date.weekday() (Monday=0).
WEEKDAYS = ['دوشنبه', 'سه‌شنبه', 'چهارشنبه', 'پنجشنبه', 'جمعه', 'شنبه', 'یکشنبه']
MIN_YEAR, MAX_YEAR = 1300, 1700

# Persian/Pashto and Arabic-Indic digits -> ASCII, so people can type either.
_DIGITS = str.maketrans('۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩', '01234567890123456789')


def normalize_digits(text):
    return str(text).translate(_DIGITS)


def today():
    return jdatetime.date.fromgregorian(date=clock.today())


def month_days(year, month):
    year, month = int(year), int(month)
    if not 1 <= month <= 12:
        raise ValueError('month')
    if month <= 6:
        return 31
    if month <= 11:
        return 30
    return 30 if jdatetime.date(year, 1, 1).isleap() else 29


def to_gregorian(year, month, day):
    """Solar y/m/d -> Gregorian ISO string. Raises ValueError for impossible dates."""
    year, month, day = int(year), int(month), int(day)
    if not MIN_YEAR <= year <= MAX_YEAR:
        raise ValueError('year')
    if not 1 <= day <= month_days(year, month):
        raise ValueError('day')
    return jdatetime.date(year, month, day).togregorian().isoformat()


def month_range(year, month):
    """(first day, first day of next month) as Gregorian ISO strings."""
    year, month = int(year), int(month)
    first = to_gregorian(year, month, 1)
    nxt = to_gregorian(year + 1, 1, 1) if month == 12 else to_gregorian(year, month + 1, 1)
    return first, nxt


def parse_text(text):
    """'1405/09/15' (Latin or Persian digits, '/' or '-') -> Gregorian ISO string."""
    match = re.fullmatch(r'\s*(\d{4})\s*[/\-.]\s*(\d{1,2})\s*[/\-.]\s*(\d{1,2})\s*', normalize_digits(text))
    if not match:
        raise ValueError('format')
    return to_gregorian(*match.groups())


def to_solar(value):
    """Gregorian date / ISO string / ISO datetime string -> jdatetime.date."""
    if isinstance(value, datetime):
        value = value.date()
    elif not isinstance(value, date):
        value = datetime.fromisoformat(str(value)).date()
    return jdatetime.date.fromgregorian(date=value)


def format_date(value):
    """'15 قوس 1405' style text; unknown input is returned unchanged."""
    try:
        jd = to_solar(value)
        return f'{jd.day} {MONTHS[jd.month - 1]} {jd.year}'
    except (ValueError, TypeError):
        return str(value or '')


def weekday_name(value):
    try:
        if not isinstance(value, date):
            value = date.fromisoformat(str(value)[:10])
        return WEEKDAYS[value.weekday()]
    except (ValueError, TypeError):
        return ''


def year_choices(span_back=5, span_forward=3):
    current = today().year
    years = list(range(max(MIN_YEAR, current - span_back), current + span_forward + 1))
    return years, [y for y in years if jdatetime.date(y, 1, 1).isleap()]

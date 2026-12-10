"""The only place that reads the system clock, so tests can replace it."""
from datetime import datetime


def now():
    return datetime.now()


def today():
    return now().date()

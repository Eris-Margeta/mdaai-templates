#!/usr/bin/env python3
# localstamp.py: gives the current local time as text, so log lines share one time format.
import os; from datetime import datetime
from zoneinfo import ZoneInfo

LOCAL_TZ = ZoneInfo(os.environ.get("TZ") or "UTC")


def stamp(t=None) -> str:
    dt = datetime.now(LOCAL_TZ) if t is None else datetime.fromtimestamp(t, LOCAL_TZ)
    return dt.strftime("%Y-%m-%d %H:%M:%S")

# linkedin/db/network_connect_stats.py
from datetime import datetime, timedelta, UTC

from sqlalchemy import func

from linkedin.db.models import NetworkConnectEvent


def record_connect_event(session: "AccountSession"):
    row = NetworkConnectEvent()
    session.db_session.add(row)
    session.db_session.commit()


def get_connect_stats(session: "AccountSession") -> dict:
    db = session.db_session
    now = datetime.now(UTC)

    day_cutoff = now - timedelta(days=1)
    week_cutoff = now - timedelta(days=7)
    month_cutoff = now - timedelta(days=30)

    day = db.query(func.count(NetworkConnectEvent.id)).filter(NetworkConnectEvent.created_at >= day_cutoff).scalar() or 0
    week = db.query(func.count(NetworkConnectEvent.id)).filter(NetworkConnectEvent.created_at >= week_cutoff).scalar() or 0
    month = db.query(func.count(NetworkConnectEvent.id)).filter(NetworkConnectEvent.created_at >= month_cutoff).scalar() or 0
    total = db.query(func.count(NetworkConnectEvent.id)).scalar() or 0

    return {
        "day": int(day),
        "week": int(week),
        "month": int(month),
        "total": int(total),
    }

from app import db


def log_action(user_id, action, detail=None):
    try:
        from app.models.sampling import AuditEvent
        ev = AuditEvent(user_id=user_id, action=action, detail=(detail or '')[:500])
        db.session.add(ev)
        db.session.commit()
    except Exception:
        db.session.rollback()

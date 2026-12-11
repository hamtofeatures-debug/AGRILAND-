from app import db
from app.utils import utcnow

class ChatSession(db.Model):
    """A SPORA conversation belonging to a logged-in user."""
    __tablename__ = 'chat_sessions'

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    title = db.Column(db.String(160), default='New chat')
    is_temporary = db.Column(db.Boolean, default=False)  # not kept after logout / can be purged
    plot_id = db.Column(db.Integer, nullable=True)
    created_at = db.Column(db.DateTime, default=utcnow)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow)

    messages = db.relationship(
        'ChatMessage', backref='session', lazy=True,
        cascade='all, delete-orphan',
        order_by='ChatMessage.created_at'
    )


class ChatMessage(db.Model):
    __tablename__ = 'chat_messages'

    id = db.Column(db.Integer, primary_key=True)
    session_id = db.Column(db.Integer, db.ForeignKey('chat_sessions.id'), nullable=False, index=True)
    role = db.Column(db.String(20), nullable=False)  # user | assistant
    content = db.Column(db.Text, nullable=False)
    intent = db.Column(db.String(40), index=True)         # what SPORA understood (assistant messages)
    feedback = db.Column(db.SmallInteger)                 # 1 = helpful, -1 = not helpful, empty = no vote
    created_at = db.Column(db.DateTime, default=utcnow)

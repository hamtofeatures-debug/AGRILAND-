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
    provider = db.Column(db.String(20), nullable=True)      # 'gemini' | 'groq' for AI answers, empty otherwise
    created_at = db.Column(db.DateTime, default=utcnow)

    attachments = db.relationship('SporaAttachment', backref='message', lazy=True,
                                  cascade='all, delete-orphan')


class SporaAttachment(db.Model):
    """A photo or video a farmer attached in SPORA. The file lives on disk (see services/spora_media);
    message_id stays empty until the message it belongs to is sent."""
    __tablename__ = 'spora_attachments'

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    message_id = db.Column(db.Integer, db.ForeignKey('chat_messages.id'), nullable=True, index=True)
    kind = db.Column(db.String(10), nullable=False)          # image | video
    mime = db.Column(db.String(60), nullable=False)
    size_bytes = db.Column(db.Integer, nullable=False)
    stored_name = db.Column(db.String(80), nullable=False)   # random name; never the uploaded file name
    created_at = db.Column(db.DateTime, default=utcnow)

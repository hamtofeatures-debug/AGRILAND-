from app import db
from app.utils import utcnow

class User(db.Model):
    __tablename__ = 'users'

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(180), unique=True, nullable=False, index=True)
    google_sub = db.Column(db.String(64), unique=True, index=True)   # Google's stable account id
    role = db.Column(db.String(20), default='user')  # user | admin
    phone = db.Column(db.String(30))
    status = db.Column(db.String(20), default='Active')
    session_version = db.Column(db.Integer, nullable=False, default=1, server_default='1')
    created_at = db.Column(db.DateTime, default=utcnow)

    chats = db.relationship('ChatSession', backref='user', lazy=True, cascade='all, delete-orphan')

    # Flask-Login interface
    @property
    def is_authenticated(self):
        return True

    @property
    def is_active(self):
        return (getattr(self, 'status', None) or 'Active') != 'Disabled'

    @property
    def is_anonymous(self):
        return False

    def get_id(self):
        # id.version -> bumping session_version logs the user out everywhere
        return f'{self.id}.{self.session_version or 1}'

    def bump_session(self):
        self.session_version = (self.session_version or 1) + 1

    @property
    def is_admin(self):
        return (self.role or '').lower() == 'admin'

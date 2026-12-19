
from datetime import datetime
from extensions import db


# ---------------- EVENT ----------------

class Event(db.Model):
    __tablename__ = "events"

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(150), nullable=False)
    description = db.Column(db.Text)
    location = db.Column(db.String(150))
    event_date = db.Column(db.Date)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    sessions = db.relationship(
        "Session",
        backref="event",
        cascade="all, delete-orphan"
    )


# ---------------- WORKSHOP SESSION ----------------

class Session(db.Model):
    __tablename__ = "sessions"

    id = db.Column(db.Integer, primary_key=True)

    event_id = db.Column(
        db.Integer,
        db.ForeignKey("events.id"),
        nullable=False
    )

    title = db.Column(db.String(150), nullable=False)

    # Corrected: Time instead of DateTime
    start_time = db.Column(db.DateTime)
    end_time = db.Column(db.DateTime)

    capacity = db.Column(db.Integer, nullable=False, default=50)

    checkins = db.relationship(
        "Checkin",
        backref="session",
        cascade="all, delete-orphan"
    )

    registrations = db.relationship(
        "Registration",
        backref="session",
        cascade="all, delete-orphan"
    )


# ---------------- PARTICIPANT ----------------

class Participant(db.Model):
    __tablename__ = "participants"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    email = db.Column(db.String(150), nullable=False)

    participant_code = db.Column(
        db.String(50),
        unique=True,
        nullable=False
    )

    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    registrations = db.relationship(
        "Registration",
        backref="participant",
        cascade="all, delete-orphan"
    )

    checkins = db.relationship(
        "Checkin",
        backref="participant",
        cascade="all, delete-orphan"
    )


# ---------------- REGISTRATION ----------------

class Registration(db.Model):
    __tablename__ = "registrations"

    id = db.Column(db.Integer, primary_key=True)

    participant_id = db.Column(
        db.Integer,
        db.ForeignKey("participants.id"),
        nullable=False
    )

    session_id = db.Column(
        db.Integer,
        db.ForeignKey("sessions.id"),
        nullable=False
    )

    registered_at = db.Column(
        db.DateTime,
        default=datetime.utcnow
    )

    __table_args__ = (
        db.UniqueConstraint(
            "participant_id",
            "session_id",
            name="unique_participant_registration"
        ),
    )


# ---------------- CHECK-IN ----------------

class Checkin(db.Model):
    __tablename__ = "checkins"

    id = db.Column(db.Integer, primary_key=True)

    participant_id = db.Column(
        db.Integer,
        db.ForeignKey("participants.id"),
        nullable=False
    )

    session_id = db.Column(
        db.Integer,
        db.ForeignKey("sessions.id"),
        nullable=False
    )

    checkin_time = db.Column(
        db.DateTime,
        default=datetime.utcnow
    )

    method = db.Column(db.String(20), nullable=False)

    __table_args__ = (
        db.UniqueConstraint(
            "participant_id",
            "session_id",
            name="unique_session_checkin"
        ),
        db.CheckConstraint(
            "method IN ('QR', 'MANUAL')",
            name="valid_checkin_method"
        )
    )


# ---------------- AUDIT HISTORY ----------------

class AuditEntry(db.Model):
    __tablename__ = "audit_entries"

    id = db.Column(db.Integer, primary_key=True)
    action = db.Column(db.String(100), nullable=False)
    actor = db.Column(db.String(100))
    old_state = db.Column(db.Text)
    new_state = db.Column(db.Text)
    result = db.Column(db.String(50))
    created_at = db.Column(
        db.DateTime,
        default=datetime.utcnow
    )


# ---------------- USER ----------------

class User(db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)

    email = db.Column(
        db.String(150),
        unique=True,
        nullable=False
    )

    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(30), nullable=False)

    __table_args__ = (
        db.CheckConstraint(
            "role IN ('ORGANIZER', 'PARTICIPANT', 'VOLUNTEER')",
            name="valid_user_role"
        ),
    )


# ---------------- QR TOKEN ----------------

class QRToken(db.Model):
    __tablename__ = "qr_tokens"

    id = db.Column(db.Integer, primary_key=True)

    token = db.Column(
        db.String(100),
        unique=True,
        nullable=False,
        index=True
    )

    participant_id = db.Column(
        db.Integer,
        db.ForeignKey("participants.id"),
        nullable=False
    )

    session_id = db.Column(
        db.Integer,
        db.ForeignKey("sessions.id"),
        nullable=False
    )

    created_at = db.Column(
        db.DateTime,
        nullable=False,
        default=datetime.utcnow
    )

    expires_at = db.Column(
        db.DateTime,
        nullable=False
    )

    revoked_at = db.Column(db.DateTime, nullable=True)

    participant = db.relationship("Participant")
    workshop_session = db.relationship("Session")

    @property
    def is_expired(self):
        return datetime.utcnow() >= self.expires_at

    @property
    def is_revoked(self):
        return self.revoked_at is not None

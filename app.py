
import csv
import os
import io
import secrets
from datetime import datetime, timedelta

import qrcode

from flask import (
    Flask, render_template, request, redirect,
    url_for, flash, session, send_file, abort, jsonify
)

from werkzeug.security import generate_password_hash, check_password_hash
from sqlalchemy.exc import IntegrityError

from extensions import db

from models import (
    User, Event, Session as WorkshopSession,
    Participant, Registration, Checkin, AuditEntry, QRToken
)


app = Flask(__name__)

app.config["SECRET_KEY"] = os.environ.get(
    "SECRET_KEY",
    "eventsync-development-key-change-before-deployment"
)
app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///eventsync.db"
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

QR_TOKEN_VALIDITY_SECONDS = 60

db.init_app(app)

with app.app_context():
    db.create_all()
    print("EventSync database ready!")


# ---------------- COMMON HELPERS ----------------

def get_logged_in_user():
    user_id = session.get("user_id")
    if not user_id:
        return None
    return db.session.get(User, user_id)


def require_role(role):
    user = get_logged_in_user()

    if not user:
        return None

    if (user.role or "").strip().upper() != role.strip().upper():
        abort(403)

    return user


def generate_participant_code():
    while True:
        code = secrets.token_hex(5).upper()

        if not Participant.query.filter_by(
            participant_code=code
        ).first():
            return code


def get_event_session(event):
    return WorkshopSession.query.filter_by(
        event_id=event.id
    ).order_by(WorkshopSession.id.asc()).first()


def get_session_counts(workshop_session):
    registered = Registration.query.filter_by(
        session_id=workshop_session.id
    ).count()

    attended = Checkin.query.filter_by(
        session_id=workshop_session.id
    ).count()

    return registered, attended


def create_qr_token(participant, workshop_session):
    token_value = secrets.token_urlsafe(32)
    current_time = datetime.utcnow()

    token = QRToken(
        token=token_value,
        participant_id=participant.id,
        session_id=workshop_session.id,
        created_at=current_time,
        expires_at=current_time + timedelta(
            seconds=QR_TOKEN_VALIDITY_SECONDS
        )
    )

    db.session.add(token)

    db.session.add(AuditEntry(
        action="QR_TOKEN_CREATED",
        actor=participant.email,
        new_state=f"Session ID: {workshop_session.id}",
        result="SUCCESS"
    ))

    db.session.commit()
    return token


# ---------------- CHECK-IN PROCESSING ----------------

def process_checkin(participant_code, session_id, method, volunteer):
    participant_code = (participant_code or "").strip().upper()

    if not participant_code:
        return False, "Please enter or scan a participant code."

    participant = Participant.query.filter_by(
        participant_code=participant_code
    ).first()

    if not participant:
        return False, "Invalid participant code. Participant not found."

    workshop_session = db.session.get(WorkshopSession, session_id)

    if not workshop_session:
        return False, "Invalid workshop session."

    registration = Registration.query.filter_by(
        participant_id=participant.id,
        session_id=workshop_session.id
    ).first()

    if not registration:
        return False, "This participant is not registered for this session."

    existing_checkin = Checkin.query.filter_by(
        participant_id=participant.id,
        session_id=workshop_session.id
    ).first()

    if existing_checkin:
        return False, (
            f"{participant.name} has already checked in for "
            f"{workshop_session.title}."
        )

    try:
        db.session.add(Checkin(
            participant_id=participant.id,
            session_id=workshop_session.id,
            method=method
        ))

        db.session.add(AuditEntry(
            action="PARTICIPANT_CHECKED_IN",
            actor=volunteer.email,
            new_state=(
                f"{participant.participant_code} | "
                f"{workshop_session.title} | {method}"
            ),
            result="SUCCESS"
        ))

        db.session.commit()

        return True, (
            f"Check-in successful! {participant.name} is marked PRESENT."
        )

    except IntegrityError:
        db.session.rollback()
        return False, "This participant has already checked in."

    except Exception as error:
        db.session.rollback()
        print("CHECK-IN ERROR:", repr(error))
        return False, "Check-in failed. Please try again."


def process_token_checkin(token_value, volunteer):
    token_value = (token_value or "").strip()

    if not token_value:
        return False, "QR token is missing."

    qr_token = QRToken.query.filter_by(token=token_value).first()

    if not qr_token:
        return False, "Invalid QR token."

    if qr_token.is_revoked:
        return False, "This QR token has been revoked."

    if qr_token.is_expired:
        db.session.add(AuditEntry(
            action="QR_TOKEN_EXPIRED",
            actor=volunteer.email,
            old_state=f"Token ID: {qr_token.id}",
            result="REJECTED"
        ))
        db.session.commit()

        return False, (
            "QR token expired. Ask the participant to generate a new QR code."
        )

    participant = db.session.get(
        Participant, qr_token.participant_id
    )

    if not participant:
        return False, "Participant not found."

    success, message = process_checkin(
        participant.participant_code,
        qr_token.session_id,
        "QR",
        volunteer
    )

    if success:
        qr_token.revoked_at = datetime.utcnow()

        db.session.add(AuditEntry(
            action="QR_TOKEN_USED",
            actor=volunteer.email,
            old_state=f"Token ID: {qr_token.id}",
            result="SUCCESS"
        ))

        db.session.commit()

    return success, message


# ---------------- HOME ----------------

@app.route("/")
def home():
    return render_template("index.html")


# ---------------- PARTICIPANT SIGNUP ----------------

@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not all([name, email, password, confirm_password]):
            flash("Please fill in all fields.")
            return render_template("signup.html")

        if len(name) < 2:
            flash("Please enter a valid name.")
            return render_template("signup.html")

        if len(password) < 8:
            flash("Password must contain at least 8 characters.")
            return render_template("signup.html")

        if password != confirm_password:
            flash("Passwords do not match.")
            return render_template("signup.html")

        if User.query.filter_by(email=email).first():
            flash("This email is already registered. Please login.")
            return render_template("signup.html")

        try:
            participant = Participant.query.filter_by(
                email=email
            ).first()

            if participant:
                participant.name = name
            else:
                participant = Participant(
                    name=name,
                    email=email,
                    participant_code=generate_participant_code()
                )
                db.session.add(participant)

            db.session.flush()

            db.session.add(User(
                name=name,
                email=email,
                password_hash=generate_password_hash(password),
                role="PARTICIPANT"
            ))

            db.session.add(AuditEntry(
                action="PARTICIPANT_ACCOUNT_CREATED",
                actor=email,
                new_state=f"{name} | {participant.participant_code}",
                result="SUCCESS"
            ))

            db.session.commit()

            flash(
                "Account created! Your Participant Code is "
                + participant.participant_code
            )
            return redirect(url_for("login"))

        except IntegrityError:
            db.session.rollback()
            flash("This email is already registered.")

        except Exception as error:
            db.session.rollback()
            print("SIGNUP ERROR:", repr(error))
            flash("Account creation failed. Please try again.")

    return render_template("signup.html")


# ---------------- LOGIN ----------------

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        user = User.query.filter_by(email=email).first()

        if user and check_password_hash(user.password_hash, password):
            session.clear()
            session["user_id"] = user.id
            flash("Login successful!")
            return redirect(url_for("dashboard"))

        flash("Invalid email or password.")

    return render_template("login.html")


# ---------------- DASHBOARD ----------------

@app.route("/dashboard")
def dashboard():
    user = get_logged_in_user()

    if not user:
        return redirect(url_for("login"))

    role = (user.role or "").upper()

    if role == "ORGANIZER":
        events = Event.query.order_by(
            Event.created_at.desc()
        ).all()

        total_events = Event.query.count()
        total_sessions = WorkshopSession.query.count()
        total_registrations = Registration.query.count()
        total_attendance = Checkin.query.count()

        event_details = []

        for event in events:
            sessions = WorkshopSession.query.filter_by(
                event_id=event.id
            ).all()

            registered_count = 0
            attended_count = 0

            for workshop_session in sessions:
                registered_count += Registration.query.filter_by(
                    session_id=workshop_session.id
                ).count()

                attended_count += Checkin.query.filter_by(
                    session_id=workshop_session.id
                ).count()

            event_details.append({
                "event": event,
                "registered": registered_count,
                "attended": attended_count
            })

        return render_template(
            "organizer_dashboard.html",
            user=user,
            events=events,
            event_details=event_details,
            total_events=total_events,
            total_sessions=total_sessions,
            total_registrations=total_registrations,
            total_attendance=total_attendance
        )

    elif role == "PARTICIPANT":
        participant = Participant.query.filter_by(
            email=user.email
        ).first()

        if not participant:
            flash("Participant profile not found.")
            return redirect(url_for("logout"))

        events = Event.query.order_by(
            Event.created_at.desc()
        ).all()

        registrations = Registration.query.filter_by(
            participant_id=participant.id
        ).all()

        registered_session_ids = [
            registration.session_id
            for registration in registrations
        ]

        for registration in registrations:
            registration.checkin = Checkin.query.filter_by(
                participant_id=participant.id,
                session_id=registration.session_id
            ).first()

        return render_template(
            "participant_dashboard.html",
            user=user,
            participant=participant,
            events=events,
            registrations=registrations,
            registered_session_ids=registered_session_ids
        )

    elif role == "VOLUNTEER":
        return redirect(url_for("volunteer_dashboard"))

    abort(403)


# ---------------- VOLUNTEER DASHBOARD ----------------

@app.route("/volunteer")
def volunteer_dashboard():
    user = require_role("VOLUNTEER")

    if not user:
        return redirect(url_for("login"))

    workshop_sessions = WorkshopSession.query.order_by(
        WorkshopSession.id.desc()
    ).all()

    recent_checkins = Checkin.query.order_by(
        Checkin.checkin_time.desc()
    ).limit(10).all()

    total_registrations = Registration.query.count()
    total_attendance = Checkin.query.count()

    return render_template(
        "volunteer_dashboard.html",
        user=user,
        workshop_sessions=workshop_sessions,
        recent_checkins=recent_checkins,
        total_registrations=total_registrations,
        total_attendance=total_attendance
    )


# ---------------- ORGANIZER WORKSHOPS ----------------

@app.route("/organizer/events", methods=["GET", "POST"])
def organizer_events():
    user = require_role("ORGANIZER")

    if not user:
        return redirect(url_for("login"))

    if request.method == "POST":
        title = request.form.get("title", "").strip()
        description = request.form.get("description", "").strip()
        location = request.form.get("location", "").strip()
        event_date_text = request.form.get("event_date", "").strip()

        session_title = request.form.get("session_title", "").strip()
        start_time_text = request.form.get("start_time", "").strip()
        end_time_text = request.form.get("end_time", "").strip()
        capacity_text = request.form.get("capacity", "10").strip()

        if not all([
            title, location, event_date_text,
            session_title, start_time_text,
            end_time_text, capacity_text
        ]):
            flash("Please fill in all required fields.")
            return redirect(url_for("organizer_events"))

        try:
            event_date = datetime.strptime(
                event_date_text, "%Y-%m-%d"
            ).date()

            start_time_value = datetime.strptime(
                start_time_text, "%H:%M"
            ).time()

            end_time_value = datetime.strptime(
                end_time_text, "%H:%M"
            ).time()

            # IMPORTANT: models.py uses db.DateTime.
            # Convert HTML time values into Python datetime objects.
            start_time = datetime.combine(
                event_date, start_time_value
            )

            end_time = datetime.combine(
                event_date, end_time_value
            )

            capacity = int(capacity_text)

            if capacity <= 0:
                raise ValueError("Capacity must be positive.")

            if end_time <= start_time:
                raise ValueError("End time must be after start time.")

            event = Event(
                title=title,
                description=description,
                location=location,
                event_date=event_date
            )

            db.session.add(event)
            db.session.flush()

            workshop_session = WorkshopSession(
                event_id=event.id,
                title=session_title,
                start_time=start_time,
                end_time=end_time,
                capacity=capacity
            )

            db.session.add(workshop_session)

            db.session.add(AuditEntry(
                action="WORKSHOP_CREATED",
                actor=user.email,
                new_state=title,
                result="SUCCESS"
            ))

            db.session.commit()
            flash("Workshop created successfully!")
            return redirect(url_for("organizer_events"))

        except ValueError as error:
            db.session.rollback()
            flash(str(error))

        except Exception as error:
            db.session.rollback()
            print("WORKSHOP CREATION ERROR:", repr(error))
            flash(f"Unable to create workshop: {error}")

        return redirect(url_for("organizer_events"))

    events = Event.query.order_by(
        Event.created_at.desc()
    ).all()

    return render_template(
        "organizer_events.html",
        user=user,
        events=events
    )


# ---------------- EDIT WORKSHOP ----------------

@app.route(
    "/organizer/events/<int:event_id>/edit",
    methods=["GET", "POST"]
)
def edit_event(event_id):
    user = require_role("ORGANIZER")

    if not user:
        return redirect(url_for("login"))

    event = db.session.get(Event, event_id)

    if not event:
        abort(404)

    workshop_session = get_event_session(event)

    if not workshop_session:
        flash("Workshop session not found.")
        return redirect(url_for("organizer_events"))

    if request.method == "POST":
        old_state = (
            f"{event.title} | {event.location} | "
            f"{event.event_date} | {workshop_session.title}"
        )

        try:
            new_title = request.form.get("title", "").strip()
            new_description = request.form.get(
                "description", ""
            ).strip()
            new_location = request.form.get(
                "location", ""
            ).strip()

            new_event_date = datetime.strptime(
                request.form.get("event_date", ""),
                "%Y-%m-%d"
            ).date()

            new_session_title = request.form.get(
                "session_title", ""
            ).strip()

            start_time_value = datetime.strptime(
                request.form.get("start_time", ""),
                "%H:%M"
            ).time()

            end_time_value = datetime.strptime(
                request.form.get("end_time", ""),
                "%H:%M"
            ).time()

            capacity = int(request.form.get("capacity", "10"))

            if not all([
                new_title, new_location, new_session_title
            ]):
                raise ValueError("Required fields cannot be empty.")

            # IMPORTANT: Store datetime objects, not time objects.
            start_time = datetime.combine(
                new_event_date, start_time_value
            )

            end_time = datetime.combine(
                new_event_date, end_time_value
            )

            if end_time <= start_time:
                raise ValueError("End time must be after start time.")

            if capacity <= 0:
                raise ValueError("Capacity must be positive.")

            registered_count = Registration.query.filter_by(
                session_id=workshop_session.id
            ).count()

            if capacity < registered_count:
                raise ValueError(
                    "Capacity cannot be less than existing registrations."
                )

            event.title = new_title
            event.description = new_description
            event.location = new_location
            event.event_date = new_event_date

            workshop_session.title = new_session_title
            workshop_session.start_time = start_time
            workshop_session.end_time = end_time
            workshop_session.capacity = capacity

            new_state = (
                f"{event.title} | {event.location} | "
                f"{event.event_date} | {workshop_session.title}"
            )

            db.session.add(AuditEntry(
                action="WORKSHOP_UPDATED",
                actor=user.email,
                old_state=old_state,
                new_state=new_state,
                result="SUCCESS"
            ))

            db.session.commit()
            flash("Workshop updated successfully!")
            return redirect(url_for("organizer_events"))

        except ValueError as error:
            db.session.rollback()
            flash(str(error))

        except Exception as error:
            db.session.rollback()
            print("WORKSHOP UPDATE ERROR:", repr(error))
            flash("Unable to update workshop.")

    return render_template(
        "edit_event.html",
        user=user,
        event=event,
        workshop_session=workshop_session
    )


# ---------------- DELETE WORKSHOP ----------------

@app.route(
    "/organizer/events/<int:event_id>/delete",
    methods=["POST"]
)
def delete_event(event_id):
    user = require_role("ORGANIZER")

    if not user:
        return redirect(url_for("login"))

    event = db.session.get(Event, event_id)

    if not event:
        abort(404)

    try:
        event_title = event.title

        sessions = WorkshopSession.query.filter_by(
            event_id=event.id
        ).all()

        for workshop_session in sessions:
            QRToken.query.filter_by(
                session_id=workshop_session.id
            ).delete(synchronize_session=False)

            Checkin.query.filter_by(
                session_id=workshop_session.id
            ).delete(synchronize_session=False)

            Registration.query.filter_by(
                session_id=workshop_session.id
            ).delete(synchronize_session=False)

            db.session.delete(workshop_session)

        db.session.add(AuditEntry(
            action="WORKSHOP_DELETED",
            actor=user.email,
            old_state=event_title,
            result="SUCCESS"
        ))

        db.session.delete(event)
        db.session.commit()

        flash("Workshop deleted successfully.")

    except Exception as error:
        db.session.rollback()
        print("DELETE WORKSHOP ERROR:", repr(error))
        flash("Unable to delete workshop.")

    return redirect(url_for("organizer_events"))


# ---------------- ORGANIZER PARTICIPANTS ----------------

@app.route("/organizer/events/<int:event_id>/participants")
def organizer_participants(event_id):
    user = require_role("ORGANIZER")

    if not user:
        return redirect(url_for("login"))

    event = db.session.get(Event, event_id)

    if not event:
        abort(404)

    workshop_session = get_event_session(event)

    if not workshop_session:
        flash("Session not found.")
        return redirect(url_for("organizer_events"))

    registrations = Registration.query.filter_by(
        session_id=workshop_session.id
    ).all()

    participant_rows = []

    for registration in registrations:
        participant = db.session.get(
            Participant, registration.participant_id
        )

        if not participant:
            continue

        checkin = Checkin.query.filter_by(
            participant_id=participant.id,
            session_id=workshop_session.id
        ).first()

        qr_tokens = QRToken.query.filter_by(
            participant_id=participant.id,
            session_id=workshop_session.id
        ).order_by(QRToken.created_at.desc()).all()

        participant_rows.append({
            "participant": participant,
            "session": workshop_session,
            "registration": registration,
            "checkin": checkin,
            "qr_tokens": qr_tokens
        })

    return render_template(
        "organizer_participants.html",
        user=user,
        event=event,
        workshop_session=workshop_session,
        participant_rows=participant_rows
    )


# ---------------- ORGANIZER ATTENDANCE REPORT ----------------

@app.route("/organizer/events/<int:event_id>/attendance")
def organizer_attendance(event_id):
    user = require_role("ORGANIZER")

    if not user:
        return redirect(url_for("login"))

    event = db.session.get(Event, event_id)

    if not event:
        abort(404)

    sessions = WorkshopSession.query.filter_by(
        event_id=event.id
    ).all()

    report_rows = []
    total_registered = 0
    total_attended = 0

    for workshop_session in sessions:
        registrations = Registration.query.filter_by(
            session_id=workshop_session.id
        ).all()

        for registration in registrations:
            participant = db.session.get(
                Participant, registration.participant_id
            )

            if not participant:
                continue

            checkin = Checkin.query.filter_by(
                participant_id=participant.id,
                session_id=workshop_session.id
            ).first()

            report_rows.append({
                "participant": participant,
                "session": workshop_session,
                "checkin": checkin
            })

            total_registered += 1

            if checkin:
                total_attended += 1

    total_absent = total_registered - total_attended

    return render_template(
        "organizer_attendance.html",
        user=user,
        event=event,
        report_rows=report_rows,
        total_registered=total_registered,
        total_attended=total_attended,
        total_absent=total_absent
    )


# ---------------- EXPORT ATTENDANCE CSV ----------------

@app.route("/organizer/events/<int:event_id>/attendance/export")
def export_attendance_csv(event_id):
    user = require_role("ORGANIZER")

    if not user:
        return redirect(url_for("login"))

    event = db.session.get(Event, event_id)

    if not event:
        abort(404)

    output = io.StringIO()
    writer = csv.writer(output)

    writer.writerow([
        "S.No", "Participant Name", "Email",
        "Participant Code", "Workshop", "Session",
        "Attendance Status", "Check-In Method", "Check-In Time"
    ])

    sessions = WorkshopSession.query.filter_by(
        event_id=event.id
    ).all()

    serial_number = 1

    for workshop_session in sessions:
        registrations = Registration.query.filter_by(
            session_id=workshop_session.id
        ).all()

        for registration in registrations:
            participant = db.session.get(
                Participant, registration.participant_id
            )

            if not participant:
                continue

            checkin = Checkin.query.filter_by(
                participant_id=participant.id,
                session_id=workshop_session.id
            ).first()

            if checkin:
                status = "Present"
                method = checkin.method or "-"
                checkin_time = (
                    checkin.checkin_time.strftime("%d-%m-%Y %I:%M %p")
                    if checkin.checkin_time else "-"
                )
            else:
                status = "Not Attended"
                method = "-"
                checkin_time = "-"

            writer.writerow([
                serial_number,
                participant.name,
                participant.email,
                participant.participant_code,
                event.title,
                workshop_session.title,
                status,
                method,
                checkin_time
            ])

            serial_number += 1

    csv_data = io.BytesIO(
        output.getvalue().encode("utf-8-sig")
    )
    output.close()

    return send_file(
        csv_data,
        mimetype="text/csv",
        as_attachment=True,
        download_name=f"EventSync_Attendance_{event.id}.csv"
    )


# ---------------- REVOKE QR TOKEN ----------------

@app.route(
    "/organizer/qr-token/<int:token_id>/revoke",
    methods=["POST"]
)
def revoke_qr_token(token_id):
    user = require_role("ORGANIZER")

    if not user:
        return redirect(url_for("login"))

    qr_token = db.session.get(QRToken, token_id)

    if not qr_token:
        abort(404)

    workshop_session = db.session.get(
        WorkshopSession, qr_token.session_id
    )

    if not workshop_session:
        abort(404)

    if qr_token.is_revoked:
        flash("This QR token is already revoked.")
        return redirect(url_for(
            "organizer_participants",
            event_id=workshop_session.event_id
        ))

    if qr_token.is_expired:
        flash("This QR token has already expired.")
        return redirect(url_for(
            "organizer_participants",
            event_id=workshop_session.event_id
        ))

    try:
        qr_token.revoked_at = datetime.utcnow()

        db.session.add(AuditEntry(
            action="QR_TOKEN_REVOKED",
            actor=user.email,
            old_state=f"Token ID: {qr_token.id}",
            new_state="REVOKED",
            result="SUCCESS"
        ))

        db.session.commit()
        flash("QR token revoked successfully.")

    except Exception as error:
        db.session.rollback()
        print("REVOKE QR ERROR:", repr(error))
        flash("Unable to revoke QR token.")

    return redirect(url_for(
        "organizer_participants",
        event_id=workshop_session.event_id
    ))


# ---------------- ORGANIZER LIVE STATS ----------------

@app.route("/organizer/live-stats")
def organizer_live_stats():
    user = require_role("ORGANIZER")

    if not user:
        return jsonify({"error": "Unauthorized"}), 403

    events = Event.query.all()

    event_stats = []

    for event in events:
        workshop_session = get_event_session(event)

        if not workshop_session:
            continue

        registered, attended = get_session_counts(
            workshop_session
        )

        event_stats.append({
            "event_id": event.id,
            "title": event.title,
            "registered": registered,
            "attended": attended,
            "not_attended": max(registered - attended, 0)
        })

    return jsonify({
        "total_events": Event.query.count(),
        "total_sessions": WorkshopSession.query.count(),
        "total_registrations": Registration.query.count(),
        "total_attendance": Checkin.query.count(),
        "event_stats": event_stats,
        "updated_at": datetime.utcnow().strftime(
            "%Y-%m-%d %H:%M:%S"
        )
    })


# ---------------- VOLUNTEER CHECK-IN ----------------

@app.route("/volunteer/check-in", methods=["GET", "POST"])
def volunteer_checkin():
    user = require_role("VOLUNTEER")

    if not user:
        return redirect(url_for("login"))

    if request.method == "POST":
        qr_value = (
            request.form.get("qr_value") or ""
        ).strip()

        participant_code = (
            request.form.get("participant_code") or ""
        ).strip()

        session_id = request.form.get("session_id")

        if qr_value:
            if qr_value.startswith("EVENTSYNC_TOKEN|"):
                token_value = qr_value.split("|", 1)[1]
                success, message = process_token_checkin(
                    token_value, user
                )

            elif qr_value.startswith("EVENTSYNC|"):
                parts = qr_value.split("|")

                if len(parts) == 3:
                    success, message = process_checkin(
                        parts[1], parts[2], "QR", user
                    )
                else:
                    success = False
                    message = "Invalid QR code format."

            else:
                success = False
                message = "Invalid QR code."

        elif participant_code and session_id:
            try:
                success, message = process_checkin(
                    participant_code,
                    int(session_id),
                    "MANUAL",
                    user
                )
            except ValueError:
                success = False
                message = "Please select a valid workshop session."

        else:
            success = False
            message = (
                "Please scan a QR code or enter participant details."
            )

        if success:
            flash(message, "success")
        else:
            flash(message, "danger")

        return redirect(url_for("volunteer_checkin"))

    workshop_sessions = WorkshopSession.query.order_by(
        WorkshopSession.id.desc()
    ).all()

    recent_checkins = Checkin.query.order_by(
        Checkin.checkin_time.desc()
    ).limit(10).all()

    return render_template(
        "volunteer_dashboard.html",
        user=user,
        workshop_sessions=workshop_sessions,
        recent_checkins=recent_checkins,
        total_registrations=Registration.query.count(),
        total_attendance=Checkin.query.count()
    )


# ---------------- PARTICIPANT REGISTER WORKSHOP ----------------

@app.route(
    "/participant/register/<int:session_id>",
    methods=["POST"]
)
def register_workshop(session_id):
    user = require_role("PARTICIPANT")

    if not user:
        return redirect(url_for("login"))

    participant = Participant.query.filter_by(
        email=user.email
    ).first()

    if not participant:
        flash("Participant profile not found.")
        return redirect(url_for("dashboard"))

    workshop_session = db.session.get(
        WorkshopSession, session_id
    )

    if not workshop_session:
        abort(404)

    existing = Registration.query.filter_by(
        participant_id=participant.id,
        session_id=workshop_session.id
    ).first()

    if existing:
        flash("You are already registered for this session.")
        return redirect(url_for("dashboard"))

    registered_count = Registration.query.filter_by(
        session_id=workshop_session.id
    ).count()

    if registered_count >= workshop_session.capacity:
        flash("Sorry! This workshop is full.")
        return redirect(url_for("dashboard"))

    try:
        db.session.add(Registration(
            participant_id=participant.id,
            session_id=workshop_session.id
        ))

        db.session.add(AuditEntry(
            action="PARTICIPANT_REGISTERED",
            actor=user.email,
            new_state=(
                f"{participant.name} | {workshop_session.title}"
            ),
            result="SUCCESS"
        ))

        db.session.commit()
        flash("Workshop registration successful!")

    except IntegrityError:
        db.session.rollback()
        flash("You are already registered for this session.")

    except Exception as error:
        db.session.rollback()
        print("REGISTRATION ERROR:", repr(error))
        flash("Registration failed. Please try again.")

    return redirect(url_for("dashboard"))


# ---------------- PARTICIPANT QR CODE ----------------

@app.route("/participant/qr/<int:registration_id>")
def participant_qr(registration_id):
    user = require_role("PARTICIPANT")

    if not user:
        return redirect(url_for("login"))

    participant = Participant.query.filter_by(
        email=user.email
    ).first()

    if not participant:
        abort(403)

    registration = db.session.get(
        Registration, registration_id
    )

    if not registration:
        abort(404)

    if registration.participant_id != participant.id:
        abort(403)

    workshop_session = db.session.get(
        WorkshopSession, registration.session_id
    )

    if not workshop_session:
        abort(404)

    token = create_qr_token(participant, workshop_session)

    qr_text = "EVENTSYNC_TOKEN|" + token.token
    qr_image = qrcode.make(qr_text)

    image_buffer = io.BytesIO()
    qr_image.save(image_buffer, format="PNG")
    image_buffer.seek(0)

    return send_file(
        image_buffer,
        mimetype="image/png",
        as_attachment=False,
        download_name="eventsync_qr.png"
    )


# ---------------- DIGITAL ATTENDANCE CERTIFICATE ----------------

@app.route("/participant/certificate/<int:registration_id>")
def participant_certificate(registration_id):
    user = require_role("PARTICIPANT")

    if not user:
        return redirect(url_for("login"))

    participant = Participant.query.filter_by(
        email=user.email
    ).first()

    if not participant:
        abort(403)

    registration = db.session.get(
        Registration, registration_id
    )

    if not registration:
        abort(404)

    if registration.participant_id != participant.id:
        abort(403)

    workshop_session = db.session.get(
        WorkshopSession, registration.session_id
    )

    if not workshop_session:
        abort(404)

    checkin = Checkin.query.filter_by(
        participant_id=participant.id,
        session_id=workshop_session.id
    ).first()

    if not checkin:
        flash(
            "Certificate is available only after attendance is marked."
        )
        return redirect(url_for("dashboard"))

    event = db.session.get(Event, workshop_session.event_id)

    return render_template(
        "certificate.html",
        user=user,
        participant=participant,
        registration=registration,
        workshop_session=workshop_session,
        event=event,
        checkin=checkin
    )


# ---------------- LOGOUT ----------------

@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.")
    return redirect(url_for("home"))


# ---------------- SEED DEMO ACCOUNTS ----------------

@app.cli.command("seed-demo")
def seed_demo():
    demo_users = [
        {
            "name": "Demo Organizer",
            "email": "organizer@eventsync.com",
            "password": "Org@12345",
            "role": "ORGANIZER"
        },
        {
            "name": "Demo Participant",
            "email": "participant@eventsync.com",
            "password": "Part@12345",
            "role": "PARTICIPANT"
        },
        {
            "name": "Demo Volunteer",
            "email": "volunteer@eventsync.com",
            "password": "Vol@12345",
            "role": "VOLUNTEER"
        }
    ]

    for item in demo_users:
        existing = User.query.filter_by(
            email=item["email"]
        ).first()

        if not existing:
            db.session.add(User(
                name=item["name"],
                email=item["email"],
                password_hash=generate_password_hash(
                    item["password"]
                ),
                role=item["role"]
            ))

    db.session.commit()

    participant_user = User.query.filter_by(
        email="participant@eventsync.com"
    ).first()

    if participant_user:
        participant = Participant.query.filter_by(
            email=participant_user.email
        ).first()

        if not participant:
            participant = Participant(
                name=participant_user.name,
                email=participant_user.email,
                participant_code=generate_participant_code()
            )
            db.session.add(participant)
            db.session.commit()

    print("EventSync database ready!")
    print("Demo accounts created or already exist!")


# ---------------- ORGANIZER AUDIT LOGS ----------------

@app.route("/organizer/audit-logs")
def organizer_audit_logs():
    user = require_role("ORGANIZER")

    if not user:
        return redirect(url_for("login"))

    audit_logs = AuditEntry.query.order_by(
        AuditEntry.created_at.desc()
    ).all()

    return render_template(
        "audit_logs.html",
        user=user,
        audit_logs=audit_logs
    )


# ---------------- RUN APPLICATION ----------------

if __name__ == "__main__":
    app.run(debug=True)

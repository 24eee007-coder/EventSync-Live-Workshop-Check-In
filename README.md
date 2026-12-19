# EventSync – Live Workshop Check-In System

## Project Overview

EventSync is a web-based workshop management and live check-in system developed using Python Flask.

It helps organizers manage workshops, participants register for sessions, and volunteers verify participant attendance using QR codes or manual participant codes.

## Technologies Used

- Python
- Flask
- Flask-SQLAlchemy
- SQLite Database
- HTML
- CSS
- JavaScript
- QR Code Generation

## Main Features

### 1. Organizer
- Create and manage workshops.
- Edit and delete workshops.
- View registered participants.
- Monitor attendance.
- View audit logs.
- Revoke QR tokens.
- View live dashboard statistics.

### 2. Participant
- Create an account and log in.
- Register for workshop sessions.
- Receive a unique participant code.
- Generate QR codes for check-in.

### 3. Volunteer
- View check-in page.
- Scan QR codes.
- Enter participant codes manually.
- Verify participant registration.
- Prevent duplicate attendance.

### 4. Security and Reliability
- Role-based access control.
- Password hashing.
- Short-lived QR tokens.
- QR token expiration and revocation.
- Duplicate check-in prevention.
- Audit history.
- Database persistence.

### 5. Search and Filter
- Search participants by name, email, participant code or session.
- Filter participants by attendance status.

### 6. Live Dashboard
- Total workshops.
- Total sessions.
- Total registrations.
- Total attendance.
- Automatic statistics refresh.

## Project Folder Structure

```text
EventSync/
│
├── app.py
├── models.py
├── extensions.py
├── instance/
├── static/
├── templates/
├── venv/
└── README.md
```

## Installation and Setup

### Step 1: Open Project Folder

Open the EventSync folder in Visual Studio Code.

### Step 2: Create Virtual Environment

```bash
python -m venv venv
```

### Step 3: Activate Virtual Environment

Windows PowerShell:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\venv\Scripts\Activate.ps1
```

### Step 4: Install Dependencies

```bash
python -m pip install Flask Flask-SQLAlchemy qrcode[pil] Flask-Login
```

### Step 5: Initialize Demo Data

```bash
python -m flask --app app seed-demo
```

### Step 6: Run the Application

```bash
python app.py
```

### Step 7: Open in Browser

```text
http://127.0.0.1:5000
```

## Demo Login Credentials

| Role | Email | Password |
|---|---|---|
| Organizer | organizer@eventsync.com | Org@12345 |
| Participant | participant@eventsync.com | Part@12345 |
| Volunteer | volunteer@eventsync.com | Vol@12345 |

## Testing Performed

- Workshop creation and management.
- Participant registration.
- QR code generation.
- Manual participant check-in.
- QR token expiration.
- QR token revocation.
- Duplicate check-in prevention.
- Concurrent check-in testing using two browsers.
- Live dashboard updates.
- Participant search and attendance filtering.
- Role-based access testing.
- Database persistence after server restart.
- Audit log verification.

## Expected Outcome

EventSync provides a centralized platform for workshop management and attendance verification. It supports QR-based and manual check-in, live attendance monitoring, secure role-based access and activity tracking.

## Conclusion

EventSync simplifies workshop registration and attendance management through a Flask-based web application. It improves the check-in process and helps organizers monitor workshop activities efficiently.

---

**Project Title:** EventSync – Live Workshop Check-In System

**Technology:** Python Flask

**Project Type:** Web Applications
"""SQLite persistence and domain operations for LifeFlow."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
import hashlib
import hmac
import os
from pathlib import Path
import re
import secrets
import sqlite3
from typing import Any, Iterator
import uuid


BLOOD_GROUPS = ("A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-")
ROLES = ("donor", "recipient", "admin")
URGENCY_LEVELS = ("Critical", "Urgent", "Scheduled")
REQUEST_STATUSES = (
    "Pending",
    "Searching for Donors",
    "Donor Contacted",
    "Fulfilled",
    "Cancelled",
    "Closed",
)
RESPONSE_STATUSES = ("Accepted", "Declined", "En Route", "Arrived", "Fulfilled", "Cancelled")
ACTIVE_REQUEST_STATUSES = ("Pending", "Searching for Donors", "Donor Contacted")
PBKDF2_ITERATIONS = 240_000
_COMPATIBLE_DONOR_GROUPS = {
    "O-": ("O-",),
    "O+": ("O+", "O-"),
    "A-": ("A-", "O-"),
    "A+": ("A+", "A-", "O+", "O-"),
    "B-": ("B-", "O-"),
    "B+": ("B+", "B-", "O+", "O-"),
    "AB-": ("AB-", "A-", "B-", "O-"),
    "AB+": BLOOD_GROUPS,
}
_DONATE_TO = {
    "O-": BLOOD_GROUPS,
    "O+": ("O+", "A+", "B+", "AB+"),
    "A-": ("A-", "A+", "AB-", "AB+"),
    "A+": ("A+", "AB+"),
    "B-": ("B-", "B+", "AB-", "AB+"),
    "B+": ("B+", "AB+"),
    "AB-": ("AB-", "AB+"),
    "AB+": ("AB+",),
}


class AppError(Exception):
    """Base exception carrying a short, user-safe message."""


class ValidationError(AppError):
    pass


class AuthenticationError(AppError):
    pass


class AuthorizationError(AppError):
    pass


class NotFoundError(AppError):
    pass


class ConflictError(AppError):
    pass


def _database_path(db_path: str | os.PathLike[str] | None = None) -> str:
    if db_path is not None:
        return os.fspath(db_path)
    return os.environ.get("LIFEFLOW_DB_PATH", str(Path(__file__).with_name("lifeflow.sqlite3")))


@contextmanager
def _connect(db_path: str | os.PathLike[str] | None = None) -> Iterator[sqlite3.Connection]:
    path = _database_path(db_path)
    if path != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=5)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 5000")
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def initialize_database(db_path: str | os.PathLike[str] | None = None) -> None:
    with _connect(db_path) as connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE COLLATE NOCASE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK (role IN ('donor', 'recipient', 'admin')),
                blood_group TEXT CHECK (blood_group IS NULL OR blood_group IN ('A+', 'A-', 'B+', 'B-', 'AB+', 'AB-', 'O+', 'O-')),
                city TEXT NOT NULL DEFAULT '',
                phone TEXT NOT NULL DEFAULT '',
                is_suspended INTEGER NOT NULL DEFAULT 0 CHECK (is_suspended IN (0, 1)),
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS donor_profiles (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL UNIQUE REFERENCES users(id) ON DELETE CASCADE,
                blood_group TEXT NOT NULL CHECK (blood_group IN ('A+', 'A-', 'B+', 'B-', 'AB+', 'AB-', 'O+', 'O-')),
                city TEXT NOT NULL,
                area TEXT NOT NULL DEFAULT '',
                age INTEGER NOT NULL CHECK (age BETWEEN 18 AND 65),
                gender TEXT NOT NULL DEFAULT 'Not specified',
                is_available INTEGER NOT NULL DEFAULT 0 CHECK (is_available IN (0, 1)),
                is_emergency_ready INTEGER NOT NULL DEFAULT 0 CHECK (is_emergency_ready IN (0, 1)),
                last_donated TEXT,
                donation_count INTEGER NOT NULL DEFAULT 0 CHECK (donation_count >= 0),
                notes TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS donor_search_idx
                ON donor_profiles (blood_group, city, is_available);
            CREATE UNIQUE INDEX IF NOT EXISTS one_admin_account
                ON users (role) WHERE role = 'admin';
            CREATE TABLE IF NOT EXISTS blood_requests (
                id TEXT PRIMARY KEY,
                recipient_user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                patient_name TEXT NOT NULL,
                patient_age INTEGER,
                gender TEXT NOT NULL DEFAULT 'Not specified',
                blood_group TEXT NOT NULL CHECK (blood_group IN ('A+', 'A-', 'B+', 'B-', 'AB+', 'AB-', 'O+', 'O-')),
                units_required INTEGER NOT NULL CHECK (units_required BETWEEN 1 AND 20),
                hospital_name TEXT NOT NULL,
                hospital_address TEXT NOT NULL,
                city TEXT NOT NULL,
                ward_bed TEXT NOT NULL DEFAULT '',
                urgency TEXT NOT NULL CHECK (urgency IN ('Critical', 'Urgent', 'Scheduled')),
                urgency_deadline TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL CHECK (status IN ('Pending', 'Searching for Donors', 'Donor Contacted', 'Fulfilled', 'Cancelled', 'Closed')),
                contact_person TEXT NOT NULL,
                contact_phone TEXT NOT NULL,
                relationship TEXT NOT NULL DEFAULT '',
                doctor_name TEXT NOT NULL DEFAULT '',
                medical_reason TEXT NOT NULL DEFAULT '',
                notes TEXT NOT NULL DEFAULT '',
                responder_name TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS request_feed_idx
                ON blood_requests (status, urgency, created_at);
            CREATE TABLE IF NOT EXISTS donor_responses (
                id TEXT PRIMARY KEY,
                request_id TEXT NOT NULL REFERENCES blood_requests(id) ON DELETE CASCADE,
                donor_user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                status TEXT NOT NULL CHECK (status IN ('Accepted', 'Declined', 'En Route', 'Arrived', 'Fulfilled', 'Cancelled')),
                message TEXT NOT NULL DEFAULT '',
                contact_phone TEXT NOT NULL DEFAULT '',
                estimated_arrival TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE (request_id, donor_user_id)
            );
            """
        )


def _hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt.hex()}${digest.hex()}"


def _verify_password(password: str, stored_hash: str) -> bool:
    try:
        algorithm, iterations, salt_hex, digest_hex = stored_hash.split("$", 3)
        if algorithm != "pbkdf2_sha256":
            return False
        candidate = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), int(iterations)
        ).hex()
        return hmac.compare_digest(candidate, digest_hex)
    except (ValueError, TypeError):
        return False


def _clean(value: Any, label: str, *, required: bool = False, limit: int = 300) -> str:
    text = "" if value is None else str(value).strip()
    if required and not text:
        raise ValidationError(f"{label} is required.")
    if len(text) > limit:
        raise ValidationError(f"{label} must be {limit} characters or fewer.")
    return text


def _blood_group(value: Any) -> str:
    group = _clean(value, "Blood group", required=True).upper()
    if group not in BLOOD_GROUPS:
        raise ValidationError("Select a valid blood group.")
    return group


def _phone(value: Any, *, required: bool = False) -> str:
    phone = _clean(value, "Phone number", required=required, limit=40)
    if phone and sum(character.isdigit() for character in phone) < 7:
        raise ValidationError("Enter a valid phone number.")
    return phone


def _date(value: Any, label: str, *, allow_empty: bool = True) -> str | None:
    text = _clean(value, label, limit=10)
    if not text and allow_empty:
        return None
    try:
        parsed = date.fromisoformat(text)
    except ValueError as exc:
        raise ValidationError(f"{label} must be a valid date.") from exc
    if parsed > date.today():
        raise ValidationError(f"{label} cannot be in the future.")
    return parsed.isoformat()


def _user(connection: sqlite3.Connection, user_id: str) -> dict[str, Any]:
    row = connection.execute(
        "SELECT id, name, email, role, blood_group, city, phone, is_suspended, created_at FROM users WHERE id = ?",
        (user_id,),
    ).fetchone()
    if row is None:
        raise NotFoundError("Account not found.")
    return dict(row)


def _require_role(connection: sqlite3.Connection, user_id: str, roles: tuple[str, ...]) -> dict[str, Any]:
    user = _user(connection, user_id)
    if user["is_suspended"]:
        raise AuthorizationError("This account has been suspended.")
    if user["role"] not in roles:
        raise AuthorizationError("You do not have permission to perform this action.")
    return user


def register_user(
    *,
    name: str,
    email: str,
    password: str,
    role: str,
    blood_group: str,
    city: str,
    phone: str,
    donor_data: dict[str, Any] | None = None,
    db_path: str | os.PathLike[str] | None = None,
) -> dict[str, Any]:
    clean_name = _clean(name, "Full name", required=True, limit=100)
    if len(clean_name) < 2:
        raise ValidationError("Full name must be at least 2 characters.")
    clean_email = _clean(email, "Email", required=True, limit=254).lower()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", clean_email):
        raise ValidationError("Enter a valid email address.")
    if len(password) < 8:
        raise ValidationError("Password must be at least 8 characters.")
    if len(password) > 1024:
        raise ValidationError("Password is too long.")
    clean_role = _clean(role, "Account role", required=True).lower()
    if clean_role == "admin":
        raise AuthorizationError("Administrator accounts must be created with the setup key.")
    if clean_role not in ("donor", "recipient"):
        raise ValidationError("Select donor or recipient as the account role.")
    group = _blood_group(blood_group)
    clean_city = _clean(city, "City", required=True, limit=100)
    clean_phone = _phone(phone, required=True)
    profile_values: dict[str, Any] | None = None

    if clean_role == "donor":
        if donor_data is None:
            raise ValidationError("Complete the donor profile and eligibility declarations.")
        try:
            age = int(donor_data.get("age"))
        except (TypeError, ValueError) as exc:
            raise ValidationError("Donors must be between 18 and 65 years old.") from exc
        if not 18 <= age <= 65:
            raise ValidationError("Donors must be between 18 and 65 years old.")
        required_attestations = (
            "weight_confirmed",
            "health_confirmed",
            "recent_tattoo_confirmed",
        )
        if not all(donor_data.get(field) is True for field in required_attestations):
            raise ValidationError("Confirm all donor eligibility declarations to continue.")
        profile_values = {
            "age": age,
            "gender": _clean(donor_data.get("gender", "Not specified"), "Gender", limit=40)
            or "Not specified",
            "area": _clean(donor_data.get("area"), "Neighborhood", limit=120),
            "last_donated": _date(donor_data.get("last_donated"), "Last donation date"),
            "is_available": int(bool(donor_data.get("is_available", False))),
            "is_emergency_ready": int(bool(donor_data.get("is_emergency_ready", False))),
            "notes": _clean(donor_data.get("notes"), "Donor notes", limit=500),
        }

    user_id = str(uuid.uuid4())
    created_at = _now()
    try:
        with _connect(db_path) as connection:
            connection.execute(
                """INSERT INTO users
                   (id, name, email, password_hash, role, blood_group, city, phone, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    user_id,
                    clean_name,
                    clean_email,
                    _hash_password(password),
                    clean_role,
                    group,
                    clean_city,
                    clean_phone,
                    created_at,
                ),
            )
            if profile_values is not None:
                connection.execute(
                    """INSERT INTO donor_profiles
                       (id, user_id, blood_group, city, area, age, gender, is_available,
                        is_emergency_ready, last_donated, notes, created_at, updated_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        str(uuid.uuid4()),
                        user_id,
                        group,
                        clean_city,
                        profile_values["area"],
                        profile_values["age"],
                        profile_values["gender"],
                        profile_values["is_available"],
                        profile_values["is_emergency_ready"],
                        profile_values["last_donated"],
                        profile_values["notes"],
                        created_at,
                        created_at,
                    ),
                )
    except sqlite3.IntegrityError as exc:
        if "users.email" in str(exc).lower() or "unique" in str(exc).lower():
            raise ConflictError("An account with this email already exists.") from exc
        raise ValidationError("The account could not be saved. Check the supplied information.") from exc
    return get_user(user_id, db_path=db_path)


def create_initial_admin(
    *,
    name: str,
    email: str,
    password: str,
    city: str,
    phone: str,
    setup_key: str,
    db_path: str | os.PathLike[str] | None = None,
) -> dict[str, Any]:
    configured_key = os.environ.get("LIFEFLOW_ADMIN_SETUP_KEY", "")
    if not configured_key or not hmac.compare_digest(setup_key, configured_key):
        raise AuthorizationError("The administrator setup key is invalid or not configured.")
    with _connect(db_path) as connection:
        admin_count = connection.execute(
            "SELECT COUNT(*) FROM users WHERE role = 'admin'"
        ).fetchone()[0]
    if admin_count:
        raise AuthorizationError("Initial administrator setup has already been completed.")
    clean_name = _clean(name, "Full name", required=True, limit=100)
    clean_email = _clean(email, "Email", required=True, limit=254).lower()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", clean_email):
        raise ValidationError("Enter a valid email address.")
    if len(password) < 12:
        raise ValidationError("Administrator passwords must be at least 12 characters.")
    clean_city = _clean(city, "City", required=True, limit=100)
    clean_phone = _phone(phone)
    user_id = str(uuid.uuid4())
    try:
        with _connect(db_path) as connection:
            connection.execute(
                """INSERT INTO users
                   (id, name, email, password_hash, role, city, phone, created_at)
                   VALUES (?, ?, ?, ?, 'admin', ?, ?, ?)""",
                (user_id, clean_name, clean_email, _hash_password(password), clean_city, clean_phone, _now()),
            )
    except sqlite3.IntegrityError as exc:
        raise ConflictError("An account with this email already exists.") from exc
    return get_user(user_id, db_path=db_path)


def get_user(user_id: str, *, db_path: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    with _connect(db_path) as connection:
        return _user(connection, user_id)


def admin_account_exists(db_path: str | os.PathLike[str] | None = None) -> bool:
    with _connect(db_path) as connection:
        return connection.execute(
            "SELECT 1 FROM users WHERE role = 'admin' LIMIT 1"
        ).fetchone() is not None


def authenticate_user(
    email: str,
    password: str,
    *,
    db_path: str | os.PathLike[str] | None = None,
) -> dict[str, Any]:
    clean_email = _clean(email, "Email", required=True, limit=254).lower()
    with _connect(db_path) as connection:
        row = connection.execute(
            "SELECT id, password_hash, is_suspended FROM users WHERE email = ? COLLATE NOCASE",
            (clean_email,),
        ).fetchone()
    if row is None or not _verify_password(password, row["password_hash"]):
        raise AuthenticationError("Email or password is incorrect.")
    if row["is_suspended"]:
        raise AuthorizationError("This account has been suspended.")
    return get_user(row["id"], db_path=db_path)


def update_user_profile(
    user_id: str,
    *,
    name: str,
    city: str,
    phone: str,
    blood_group: str,
    db_path: str | os.PathLike[str] | None = None,
) -> dict[str, Any]:
    clean_name = _clean(name, "Full name", required=True, limit=100)
    if len(clean_name) < 2:
        raise ValidationError("Full name must be at least 2 characters.")
    clean_city = _clean(city, "City", required=True, limit=100)
    clean_phone = _phone(phone)
    group = _blood_group(blood_group)
    with _connect(db_path) as connection:
        user = _user(connection, user_id)
        if user["is_suspended"]:
            raise AuthorizationError("This account has been suspended.")
        connection.execute(
            "UPDATE users SET name = ?, city = ?, phone = ?, blood_group = ? WHERE id = ?",
            (clean_name, clean_city, clean_phone, group, user_id),
        )
        connection.execute(
            """UPDATE donor_profiles SET blood_group = ?, city = ?, updated_at = ?
               WHERE user_id = ?""",
            (group, clean_city, _now(), user_id),
        )
    return get_user(user_id, db_path=db_path)


def get_donor_profile(
    user_id: str,
    *,
    db_path: str | os.PathLike[str] | None = None,
) -> dict[str, Any]:
    with _connect(db_path) as connection:
        profile = connection.execute(
            """SELECT d.*, u.name, u.email, u.phone FROM donor_profiles d
               JOIN users u ON u.id = d.user_id WHERE d.user_id = ?""",
            (user_id,),
        ).fetchone()
    if profile is None:
        raise NotFoundError("No donor profile is registered for this account.")
    return dict(profile)


def update_donor_profile(
    user_id: str,
    *,
    blood_group: str,
    city: str,
    area: str,
    age: int,
    gender: str,
    last_donated: str | None,
    is_available: bool,
    is_emergency_ready: bool,
    notes: str,
    phone: str,
    db_path: str | os.PathLike[str] | None = None,
) -> dict[str, Any]:
    group = _blood_group(blood_group)
    clean_city = _clean(city, "City", required=True, limit=100)
    clean_area = _clean(area, "Neighborhood", limit=120)
    try:
        clean_age = int(age)
    except (TypeError, ValueError) as exc:
        raise ValidationError("Donors must be between 18 and 65 years old.") from exc
    if not 18 <= clean_age <= 65:
        raise ValidationError("Donors must be between 18 and 65 years old.")
    donated = _date(last_donated, "Last donation date")
    clean_gender = _clean(gender, "Gender", limit=40) or "Not specified"
    clean_notes = _clean(notes, "Donor notes", limit=500)
    clean_phone = _phone(phone)
    with _connect(db_path) as connection:
        user = _require_role(connection, user_id, ("donor",))
        profile = connection.execute(
            "SELECT id FROM donor_profiles WHERE user_id = ?", (user_id,)
        ).fetchone()
        if profile is None:
            raise NotFoundError("No donor profile is registered for this account.")
        connection.execute(
            """UPDATE donor_profiles SET blood_group = ?, city = ?, area = ?, age = ?,
               gender = ?, last_donated = ?, is_available = ?, is_emergency_ready = ?,
               notes = ?, updated_at = ? WHERE user_id = ?""",
            (
                group,
                clean_city,
                clean_area,
                clean_age,
                clean_gender,
                donated,
                int(bool(is_available)),
                int(bool(is_emergency_ready)),
                clean_notes,
                _now(),
                user_id,
            ),
        )
        connection.execute(
            "UPDATE users SET blood_group = ?, city = ?, phone = ? WHERE id = ?",
            (group, clean_city, clean_phone, user_id),
        )
    return get_donor_profile(user["id"], db_path=db_path)


def set_donor_availability(
    user_id: str,
    is_available: bool,
    *,
    db_path: str | os.PathLike[str] | None = None,
) -> dict[str, Any]:
    with _connect(db_path) as connection:
        _require_role(connection, user_id, ("donor",))
        profile = connection.execute(
            "SELECT id FROM donor_profiles WHERE user_id = ?", (user_id,)
        ).fetchone()
        if profile is None:
            raise NotFoundError("No donor profile is registered for this account.")
        connection.execute(
            "UPDATE donor_profiles SET is_available = ?, updated_at = ? WHERE user_id = ?",
            (int(bool(is_available)), _now(), user_id),
        )
    return get_donor_profile(user_id, db_path=db_path)


def _mask_phone(phone: str) -> str:
    digits = "".join(character for character in phone if character.isdigit())
    if len(digits) < 4:
        return "Hidden"
    return f"Hidden ending {digits[-2:]}"


def _in_cooldown(last_donated: str | None) -> bool:
    if not last_donated:
        return False
    try:
        return date.fromisoformat(last_donated) > date.today() - timedelta(days=56)
    except ValueError:
        return True


def search_donors(
    *,
    blood_group: str = "",
    city: str = "",
    search: str = "",
    available_only: bool = False,
    emergency_ready_only: bool = False,
    sort_by: str = "availability",
    viewer_role: str | None = None,
    db_path: str | os.PathLike[str] | None = None,
) -> list[dict[str, Any]]:
    conditions: list[str] = []
    parameters: list[Any] = []
    group = _clean(blood_group, "Blood group", limit=4)
    if group:
        group = _blood_group(group)
        conditions.append("d.blood_group = ?")
        parameters.append(group)
    clean_city = _clean(city, "City", limit=100)
    if clean_city:
        conditions.append("d.city = ? COLLATE NOCASE")
        parameters.append(clean_city)
    query = _clean(search, "Search", limit=100)
    if query:
        conditions.append("(u.name LIKE ? OR d.city LIKE ? OR d.area LIKE ?)")
        wildcard = f"%{query}%"
        parameters.extend((wildcard, wildcard, wildcard))
    if available_only:
        conditions.append("d.is_available = 1")
    if emergency_ready_only:
        conditions.append("d.is_emergency_ready = 1")
    order_by = {
        "availability": "d.is_available DESC, d.is_emergency_ready DESC, d.donation_count DESC",
        "city": "d.city COLLATE NOCASE, d.area COLLATE NOCASE",
        "newest": "d.created_at DESC",
        "group": "d.blood_group, d.city COLLATE NOCASE",
    }.get(sort_by, "d.is_available DESC, d.is_emergency_ready DESC, d.donation_count DESC")
    where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    with _connect(db_path) as connection:
        rows = connection.execute(
            f"""SELECT d.id, d.user_id, d.blood_group, d.city, d.area, d.age, d.gender,
                       d.is_available, d.is_emergency_ready, d.last_donated, d.donation_count,
                       d.created_at, u.name, u.phone
                FROM donor_profiles d JOIN users u ON u.id = d.user_id
                {where} ORDER BY {order_by} LIMIT 200""",
            parameters,
        ).fetchall()
    results = []
    for row in rows:
        donor = dict(row)
        donor["is_available"] = bool(donor["is_available"])
        donor["is_emergency_ready"] = bool(donor["is_emergency_ready"])
        donor["phone"] = donor["phone"] if viewer_role == "admin" else _mask_phone(donor["phone"])
        if viewer_role != "admin":
            donor["name"] = f"{donor['name'].split()[0][0]}. {donor['name'].split()[-1]}" if donor["name"].split() else "Donor"
        donor["availability_note"] = "Self-reported; hospital screening required"
        results.append(donor)
    return results


def create_blood_request(
    user_id: str,
    *,
    patient_name: str,
    patient_age: int | None,
    gender: str,
    blood_group: str,
    units_required: int,
    hospital_name: str,
    hospital_address: str,
    city: str,
    ward_bed: str,
    urgency: str,
    urgency_deadline: str,
    contact_person: str,
    contact_phone: str,
    relationship: str = "",
    doctor_name: str = "",
    medical_reason: str = "",
    notes: str = "",
    db_path: str | os.PathLike[str] | None = None,
) -> dict[str, Any]:
    clean_patient = _clean(patient_name, "Patient name", required=True, limit=100)
    group = _blood_group(blood_group)
    try:
        units = int(units_required)
    except (TypeError, ValueError) as exc:
        raise ValidationError("Units required must be from 1 to 20.") from exc
    if not 1 <= units <= 20:
        raise ValidationError("Units required must be from 1 to 20.")
    age = None
    if patient_age not in (None, ""):
        try:
            age = int(patient_age)
        except (TypeError, ValueError) as exc:
            raise ValidationError("Patient age must be a number from 0 to 120.") from exc
        if not 0 <= age <= 120:
            raise ValidationError("Patient age must be a number from 0 to 120.")
    clean_urgency = _clean(urgency, "Urgency", required=True)
    if clean_urgency not in URGENCY_LEVELS:
        raise ValidationError("Select a valid urgency level.")
    values = (
        clean_patient,
        age,
        _clean(gender, "Gender", limit=40) or "Not specified",
        group,
        units,
        _clean(hospital_name, "Hospital name", required=True, limit=150),
        _clean(hospital_address, "Hospital address", required=True, limit=250),
        _clean(city, "City", required=True, limit=100),
        _clean(ward_bed, "Ward or bed", limit=120),
        clean_urgency,
        _clean(urgency_deadline, "Urgency deadline", limit=80),
        _clean(contact_person, "Contact person", required=True, limit=100),
        _phone(contact_phone, required=True),
        _clean(relationship, "Relationship", limit=80),
        _clean(doctor_name, "Doctor name", limit=100),
        _clean(medical_reason, "Medical reason", limit=300),
        _clean(notes, "Request notes", limit=500),
    )
    request_id = f"req-{uuid.uuid4().hex[:10]}"
    created_at = _now()
    with _connect(db_path) as connection:
        _require_role(connection, user_id, ("recipient", "admin"))
        connection.execute(
            """INSERT INTO blood_requests
               (id, recipient_user_id, patient_name, patient_age, gender, blood_group,
                units_required, hospital_name, hospital_address, city, ward_bed, urgency,
                urgency_deadline, status, contact_person, contact_phone, relationship,
                doctor_name, medical_reason, notes, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Pending', ?, ?, ?, ?, ?, ?, ?, ?)""",
            (request_id, user_id, *values, created_at, created_at),
        )
    return get_request(request_id, user_id=user_id, viewer_role="recipient", db_path=db_path)


def get_request(
    request_id: str,
    *,
    user_id: str | None = None,
    viewer_role: str | None = None,
    db_path: str | os.PathLike[str] | None = None,
) -> dict[str, Any]:
    with _connect(db_path) as connection:
        row = connection.execute("SELECT * FROM blood_requests WHERE id = ?", (request_id,)).fetchone()
        if row is None:
            raise NotFoundError("Blood request not found.")
        request = dict(row)
        if viewer_role != "admin" and user_id != request["recipient_user_id"]:
            raise AuthorizationError("You can only view your own request details.")
    return request


def list_active_requests(
    *,
    blood_group: str = "",
    city: str = "",
    urgency: str = "",
    db_path: str | os.PathLike[str] | None = None,
) -> list[dict[str, Any]]:
    conditions = ["status IN ('Pending', 'Searching for Donors', 'Donor Contacted')"]
    parameters: list[Any] = []
    if blood_group:
        conditions.append("blood_group = ?")
        parameters.append(_blood_group(blood_group))
    if city.strip():
        conditions.append("city = ? COLLATE NOCASE")
        parameters.append(_clean(city, "City", limit=100))
    if urgency:
        if urgency not in URGENCY_LEVELS:
            raise ValidationError("Select a valid urgency level.")
        conditions.append("urgency = ?")
        parameters.append(urgency)
    with _connect(db_path) as connection:
        rows = connection.execute(
            f"""SELECT id, blood_group, units_required, hospital_name, city, urgency,
                       urgency_deadline, status, created_at
                FROM blood_requests WHERE {' AND '.join(conditions)}
                ORDER BY CASE urgency WHEN 'Critical' THEN 0 WHEN 'Urgent' THEN 1 ELSE 2 END,
                         created_at DESC LIMIT 200""",
            parameters,
        ).fetchall()
    return [dict(row) for row in rows]


def list_user_requests(
    user_id: str,
    *,
    db_path: str | os.PathLike[str] | None = None,
) -> list[dict[str, Any]]:
    with _connect(db_path) as connection:
        _user(connection, user_id)
        rows = connection.execute(
            "SELECT * FROM blood_requests WHERE recipient_user_id = ? ORDER BY created_at DESC",
            (user_id,),
        ).fetchall()
    return [dict(row) for row in rows]


def list_donor_requests(
    user_id: str,
    *,
    db_path: str | os.PathLike[str] | None = None,
) -> list[dict[str, Any]]:
    with _connect(db_path) as connection:
        _require_role(connection, user_id, ("donor",))
        profile = connection.execute(
            "SELECT * FROM donor_profiles WHERE user_id = ?", (user_id,)
        ).fetchone()
        if profile is None:
            return []
        compatible = _DONATE_TO[profile["blood_group"]]
        placeholders = ",".join("?" for _ in compatible)
        rows = connection.execute(
            f"""SELECT id, blood_group, units_required, hospital_name, city, urgency,
                       urgency_deadline, status, created_at
                FROM blood_requests
                WHERE status IN ('Pending', 'Searching for Donors', 'Donor Contacted')
                  AND blood_group IN ({placeholders})
                ORDER BY CASE WHEN city = ? COLLATE NOCASE THEN 0 ELSE 1 END,
                         CASE urgency WHEN 'Critical' THEN 0 WHEN 'Urgent' THEN 1 ELSE 2 END,
                         created_at DESC LIMIT 200""",
            (*compatible, profile["city"]),
        ).fetchall()
    return [dict(row) for row in rows]


def update_request_status(
    request_id: str,
    status: str,
    *,
    user_id: str,
    responder_name: str = "",
    db_path: str | os.PathLike[str] | None = None,
) -> dict[str, Any]:
    if status not in REQUEST_STATUSES:
        raise ValidationError("Select a valid request status.")
    with _connect(db_path) as connection:
        user = _user(connection, user_id)
        request = connection.execute(
            "SELECT recipient_user_id FROM blood_requests WHERE id = ?", (request_id,)
        ).fetchone()
        if request is None:
            raise NotFoundError("Blood request not found.")
        if user["is_suspended"] or (
            user["role"] != "admin" and request["recipient_user_id"] != user_id
        ):
            raise AuthorizationError("You can only update your own requests.")
        connection.execute(
            "UPDATE blood_requests SET status = ?, responder_name = ?, updated_at = ? WHERE id = ?",
            (status, _clean(responder_name, "Responder name", limit=100), _now(), request_id),
        )
    return get_request(request_id, user_id=user_id, viewer_role=user["role"], db_path=db_path)


def find_matching_donors(
    request_id: str,
    *,
    user_id: str,
    db_path: str | os.PathLike[str] | None = None,
) -> list[dict[str, Any]]:
    with _connect(db_path) as connection:
        viewer = _user(connection, user_id)
        request = connection.execute(
            "SELECT * FROM blood_requests WHERE id = ?", (request_id,)
        ).fetchone()
        if request is None:
            raise NotFoundError("Blood request not found.")
        if viewer["is_suspended"] or (
            viewer["role"] != "admin" and request["recipient_user_id"] != user_id
        ):
            raise AuthorizationError("Only the request owner or an administrator can view matches.")
        compatible = _COMPATIBLE_DONOR_GROUPS[request["blood_group"]]
        placeholders = ",".join("?" for _ in compatible)
        cooldown = (date.today() - timedelta(days=56)).isoformat()
        rows = connection.execute(
              f"""SELECT d.id, d.user_id, d.blood_group, d.city, d.area, d.age, d.gender,
                  d.is_available, d.is_emergency_ready, d.last_donated, d.donation_count,
                  u.name
                FROM donor_profiles d JOIN users u ON u.id = d.user_id
                WHERE d.blood_group IN ({placeholders}) AND d.is_available = 1
                  AND (d.last_donated IS NULL OR d.last_donated <= ?)
                ORDER BY CASE WHEN d.city = ? COLLATE NOCASE THEN 0 ELSE 1 END,
                         d.is_emergency_ready DESC, d.donation_count DESC LIMIT 100""",
            (*compatible, cooldown, request["city"]),
        ).fetchall()
    candidates = []
    for row in rows:
        candidate = dict(row)
        candidate["is_available"] = bool(candidate["is_available"])
        candidate["is_emergency_ready"] = bool(candidate["is_emergency_ready"])
        candidate["is_same_city"] = candidate["city"].casefold() == request["city"].casefold()
        candidate["availability_note"] = "Self-reported; hospital screening required"
        candidates.append(candidate)
    return candidates


def respond_to_request(
    request_id: str,
    *,
    donor_user_id: str,
    message: str = "",
    contact_phone: str = "",
    estimated_arrival: str = "",
    db_path: str | os.PathLike[str] | None = None,
) -> dict[str, Any]:
    clean_message = _clean(message, "Message", limit=500)
    clean_phone = _phone(contact_phone)
    clean_arrival = _clean(estimated_arrival, "Estimated arrival", limit=80)
    with _connect(db_path) as connection:
        donor = _require_role(connection, donor_user_id, ("donor",))
        profile = connection.execute(
            "SELECT is_available, last_donated FROM donor_profiles WHERE user_id = ?",
            (donor_user_id,),
        ).fetchone()
        if profile is None:
            raise NotFoundError("No donor profile is registered for this account.")
        if not profile["is_available"] or _in_cooldown(profile["last_donated"]):
            raise ValidationError("Your profile is unavailable or within the 56-day recorded donation interval.")
        request = connection.execute(
            "SELECT status FROM blood_requests WHERE id = ?", (request_id,)
        ).fetchone()
        if request is None:
            raise NotFoundError("Blood request not found.")
        if request["status"] not in ACTIVE_REQUEST_STATUSES:
            raise ValidationError("This blood request is no longer accepting responses.")
        created_at = _now()
        response_id = str(uuid.uuid4())
        try:
            connection.execute(
                """INSERT INTO donor_responses
                   (id, request_id, donor_user_id, status, message, contact_phone,
                    estimated_arrival, created_at, updated_at)
                   VALUES (?, ?, ?, 'Accepted', ?, ?, ?, ?, ?)""",
                (
                    response_id,
                    request_id,
                    donor_user_id,
                    clean_message,
                    clean_phone or donor["phone"],
                    clean_arrival,
                    created_at,
                    created_at,
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise ConflictError("You have already responded to this request.") from exc
        connection.execute(
            """UPDATE blood_requests SET status = 'Donor Contacted', responder_name = ?,
               updated_at = ? WHERE id = ?""",
            (f"{donor['name']} ({donor['blood_group'] or 'donor'})", created_at, request_id),
        )
    return {"id": response_id, "request_id": request_id, "status": "Accepted", "created_at": created_at}


def get_request_responses(
    request_id: str,
    *,
    user_id: str,
    db_path: str | os.PathLike[str] | None = None,
) -> list[dict[str, Any]]:
    with _connect(db_path) as connection:
        viewer = _user(connection, user_id)
        request = connection.execute(
            "SELECT recipient_user_id FROM blood_requests WHERE id = ?", (request_id,)
        ).fetchone()
        if request is None:
            raise NotFoundError("Blood request not found.")
        if viewer["is_suspended"] or (
            viewer["role"] != "admin" and request["recipient_user_id"] != user_id
        ):
            raise AuthorizationError("Only the request owner or an administrator can view donor responses.")
        rows = connection.execute(
            """SELECT r.id, r.status, r.message, r.contact_phone, r.estimated_arrival,
                      r.created_at, u.name AS donor_name, u.blood_group,
                      d.city, d.area, d.donation_count
               FROM donor_responses r JOIN users u ON u.id = r.donor_user_id
               LEFT JOIN donor_profiles d ON d.user_id = r.donor_user_id
               WHERE r.request_id = ? ORDER BY r.created_at DESC""",
            (request_id,),
        ).fetchall()
    return [dict(row) for row in rows]


def list_my_responses(
    donor_user_id: str,
    *,
    db_path: str | os.PathLike[str] | None = None,
) -> list[dict[str, Any]]:
    with _connect(db_path) as connection:
        _require_role(connection, donor_user_id, ("donor",))
        rows = connection.execute(
            """SELECT r.id, r.status AS response_status, r.message, r.estimated_arrival,
                      r.created_at, b.id AS request_id, b.blood_group, b.units_required,
                      b.hospital_name, b.city, b.urgency, b.status AS request_status
               FROM donor_responses r JOIN blood_requests b ON b.id = r.request_id
               WHERE r.donor_user_id = ? ORDER BY r.created_at DESC""",
            (donor_user_id,),
        ).fetchall()
    return [dict(row) for row in rows]


def update_response_status(
    response_id: str,
    status: str,
    *,
    user_id: str,
    db_path: str | os.PathLike[str] | None = None,
) -> dict[str, Any]:
    if status not in RESPONSE_STATUSES:
        raise ValidationError("Select a valid donor response status.")
    with _connect(db_path) as connection:
        viewer = _user(connection, user_id)
        response = connection.execute(
            """SELECT r.*, b.recipient_user_id FROM donor_responses r
               JOIN blood_requests b ON b.id = r.request_id WHERE r.id = ?""",
            (response_id,),
        ).fetchone()
        if response is None:
            raise NotFoundError("Donor response not found.")
        allowed = viewer["role"] == "admin" or user_id in (
            response["donor_user_id"],
            response["recipient_user_id"],
        )
        if viewer["is_suspended"] or not allowed:
            raise AuthorizationError("You cannot update this donor response.")
        connection.execute(
            "UPDATE donor_responses SET status = ?, updated_at = ? WHERE id = ?",
            (status, _now(), response_id),
        )
    return {"id": response_id, "status": status}


def get_admin_stats(
    admin_user_id: str,
    *,
    db_path: str | os.PathLike[str] | None = None,
) -> dict[str, Any]:
    with _connect(db_path) as connection:
        _require_role(connection, admin_user_id, ("admin",))
        users = connection.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        donors = connection.execute("SELECT COUNT(*) FROM donor_profiles").fetchone()[0]
        available = connection.execute(
            "SELECT COUNT(*) FROM donor_profiles WHERE is_available = 1"
        ).fetchone()[0]
        requests = connection.execute("SELECT COUNT(*) FROM blood_requests").fetchone()[0]
        active = connection.execute(
            "SELECT COUNT(*) FROM blood_requests WHERE status IN ('Pending', 'Searching for Donors', 'Donor Contacted')"
        ).fetchone()[0]
        fulfilled = connection.execute(
            "SELECT COUNT(*) FROM blood_requests WHERE status = 'Fulfilled'"
        ).fetchone()[0]
        critical = connection.execute(
            """SELECT COUNT(*) FROM blood_requests WHERE urgency = 'Critical'
               AND status IN ('Pending', 'Searching for Donors', 'Donor Contacted')"""
        ).fetchone()[0]
        supply_rows = connection.execute(
            "SELECT blood_group, COUNT(*) AS count FROM donor_profiles WHERE is_available = 1 GROUP BY blood_group"
        ).fetchall()
        demand_rows = connection.execute(
            """SELECT blood_group, SUM(units_required) AS count FROM blood_requests
               WHERE status IN ('Pending', 'Searching for Donors', 'Donor Contacted')
               GROUP BY blood_group"""
        ).fetchall()
    supply = {row["blood_group"]: row["count"] for row in supply_rows}
    demand = {row["blood_group"]: row["count"] for row in demand_rows}
    inventory = [
        {
            "blood_group": group,
            "available_donors": supply.get(group, 0),
            "open_request_units": demand.get(group, 0),
        }
        for group in BLOOD_GROUPS
    ]
    return {
        "total_users": users,
        "total_donors": donors,
        "available_donors": available,
        "total_requests": requests,
        "active_requests": active,
        "fulfilled_requests": fulfilled,
        "critical_requests": critical,
        "fulfillment_rate": round(fulfilled / requests * 100, 1) if requests else 0.0,
        "inventory": inventory,
    }


def list_admin_users(
    admin_user_id: str,
    *,
    search: str = "",
    role: str = "",
    db_path: str | os.PathLike[str] | None = None,
) -> list[dict[str, Any]]:
    conditions: list[str] = []
    parameters: list[Any] = []
    query = _clean(search, "Search", limit=100)
    if query:
        pattern = f"%{query}%"
        conditions.append("(name LIKE ? OR email LIKE ? OR city LIKE ?)")
        parameters.extend((pattern, pattern, pattern))
    if role:
        if role not in ROLES:
            raise ValidationError("Select a valid account role.")
        conditions.append("role = ?")
        parameters.append(role)
    where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    with _connect(db_path) as connection:
        _require_role(connection, admin_user_id, ("admin",))
        rows = connection.execute(
            f"""SELECT id, name, email, role, blood_group, city, phone, is_suspended, created_at
                FROM users {where} ORDER BY created_at DESC LIMIT 500""",
            parameters,
        ).fetchall()
    return [dict(row) for row in rows]


def list_admin_donors(
    admin_user_id: str,
    *,
    search: str = "",
    db_path: str | os.PathLike[str] | None = None,
) -> list[dict[str, Any]]:
    query = _clean(search, "Search", limit=100)
    pattern = f"%{query}%"
    with _connect(db_path) as connection:
        _require_role(connection, admin_user_id, ("admin",))
        rows = connection.execute(
            """SELECT d.id, d.user_id, d.blood_group, d.city, d.area, d.age, d.gender,
                      d.is_available, d.is_emergency_ready, d.last_donated, d.donation_count,
                      u.name, u.email, u.phone, u.is_suspended
               FROM donor_profiles d JOIN users u ON u.id = d.user_id
               WHERE (? = '' OR u.name LIKE ? OR d.city LIKE ? OR d.blood_group LIKE ?)
               ORDER BY d.created_at DESC LIMIT 500""",
            (query, pattern, pattern, pattern),
        ).fetchall()
    return [dict(row) for row in rows]


def list_admin_requests(
    admin_user_id: str,
    *,
    search: str = "",
    status: str = "",
    db_path: str | os.PathLike[str] | None = None,
) -> list[dict[str, Any]]:
    query = _clean(search, "Search", limit=100)
    pattern = f"%{query}%"
    if status and status not in REQUEST_STATUSES:
        raise ValidationError("Select a valid request status.")
    with _connect(db_path) as connection:
        _require_role(connection, admin_user_id, ("admin",))
        rows = connection.execute(
            """SELECT b.*, u.name AS requester_name, u.email AS requester_email
               FROM blood_requests b JOIN users u ON u.id = b.recipient_user_id
               WHERE (? = '' OR b.status = ?)
                 AND (? = '' OR b.patient_name LIKE ? OR b.hospital_name LIKE ?
                      OR b.city LIKE ? OR b.blood_group LIKE ?)
               ORDER BY b.created_at DESC LIMIT 500""",
            (status, status, query, pattern, pattern, pattern, pattern),
        ).fetchall()
    return [dict(row) for row in rows]


def set_user_suspension(
    admin_user_id: str,
    target_user_id: str,
    is_suspended: bool,
    *,
    db_path: str | os.PathLike[str] | None = None,
) -> dict[str, Any]:
    with _connect(db_path) as connection:
        _require_role(connection, admin_user_id, ("admin",))
        if admin_user_id == target_user_id:
            raise ValidationError("Administrators cannot suspend their own account.")
        target = connection.execute("SELECT id FROM users WHERE id = ?", (target_user_id,)).fetchone()
        if target is None:
            raise NotFoundError("User account not found.")
        connection.execute(
            "UPDATE users SET is_suspended = ? WHERE id = ?",
            (int(bool(is_suspended)), target_user_id),
        )
    return get_user(target_user_id, db_path=db_path)


def delete_donor_profile(
    admin_user_id: str,
    profile_id: str,
    *,
    db_path: str | os.PathLike[str] | None = None,
) -> None:
    with _connect(db_path) as connection:
        _require_role(connection, admin_user_id, ("admin",))
        result = connection.execute("DELETE FROM donor_profiles WHERE id = ?", (profile_id,))
        if result.rowcount == 0:
            raise NotFoundError("Donor profile not found.")


def delete_blood_request(
    admin_user_id: str,
    request_id: str,
    *,
    db_path: str | os.PathLike[str] | None = None,
) -> None:
    with _connect(db_path) as connection:
        _require_role(connection, admin_user_id, ("admin",))
        result = connection.execute("DELETE FROM blood_requests WHERE id = ?", (request_id,))
        if result.rowcount == 0:
            raise NotFoundError("Blood request not found.")


def build_admin_report(
    admin_user_id: str,
    *,
    db_path: str | os.PathLike[str] | None = None,
) -> dict[str, Any]:
    stats = get_admin_stats(admin_user_id, db_path=db_path)
    with _connect(db_path) as connection:
        _require_role(connection, admin_user_id, ("admin",))
        requests = connection.execute(
            """SELECT id, blood_group, units_required, hospital_name, city, urgency,
                      status, created_at FROM blood_requests ORDER BY created_at DESC LIMIT 500"""
        ).fetchall()
        donors = connection.execute(
            """SELECT blood_group, city, is_available, is_emergency_ready, created_at
               FROM donor_profiles ORDER BY created_at DESC LIMIT 500"""
        ).fetchall()
        admin = _user(connection, admin_user_id)
    return {
        "system": "LifeFlow Blood Donor Coordination System",
        "generated_at": _now(),
        "generated_by": admin["email"],
        "summary": {key: value for key, value in stats.items() if key != "inventory"},
        "blood_group_inventory": stats["inventory"],
        "requests": [dict(row) for row in requests],
        "donors": [dict(row) for row in donors],
        "data_notice": "Availability and blood groups are self-reported and are not clinical verification.",
    }
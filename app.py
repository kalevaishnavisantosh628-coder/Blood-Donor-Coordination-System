"""LifeFlow: Python-only Streamlit blood donor coordination application."""

from __future__ import annotations

from datetime import date
import json
import os

import pandas as pd
import streamlit as st

import database as db


st.set_page_config(
    page_title="LifeFlow | Blood Coordination",
    page_icon="🩸",
    layout="wide",
    initial_sidebar_state="expanded",
)
db.initialize_database()


def _show_error(error: Exception) -> None:
    if isinstance(error, db.AppError):
        st.error(str(error))
    else:
        st.error("We could not complete that action. Check the information and try again.")


def _current_user() -> dict | None:
    user_id = st.session_state.get("user_id")
    if not user_id:
        return None
    try:
        user = db.get_user(user_id)
    except db.NotFoundError:
        st.session_state.pop("user_id", None)
        return None
    if user["is_suspended"]:
        st.session_state.pop("user_id", None)
        st.warning("This account has been suspended. Contact a platform administrator.")
        return None
    return user


def _blood(group: str) -> str:
    return f"🩸 {group}"


def _navigate(page: str) -> None:
    st.session_state["navigation"] = page


def _header(user: dict | None) -> None:
    st.markdown(
        """
        <style>
        :root {
            color-scheme: light;
            --lifeflow-red: #df2632;
            --lifeflow-ink: #172b3b;
            --lifeflow-muted: #637487;
            --lifeflow-border: #e4ebf0;
            --lifeflow-surface: #ffffff;
        }
        [data-testid="stAppViewContainer"] { background: #f7f9fb; }
        [data-testid="stHeader"] { background: transparent; }
        [data-testid="stMainBlockContainer"] {
            max-width: 1240px;
            padding-top: 1.2rem;
            padding-bottom: 3rem;
        }
        [data-testid="stSidebar"] { display: none; }
        h1, h2, h3, h4 { color: var(--lifeflow-ink); letter-spacing: -0.035em; }
        h1 { font-weight: 760; }
        p, label, [data-testid="stCaptionContainer"] { color: var(--lifeflow-muted); }
        [data-testid="stMetric"] {
            background: var(--lifeflow-surface);
            border: 1px solid var(--lifeflow-border);
            border-radius: 14px;
            padding: 1rem 1.1rem;
            box-shadow: 0 5px 18px rgba(23, 43, 59, .035);
        }
        [data-testid="stMetricLabel"] { color: var(--lifeflow-muted); }
        [data-testid="stMetricValue"] { color: var(--lifeflow-ink); font-weight: 750; }
        div[data-testid="stVerticalBlockBorderWrapper"] {
            border-color: var(--lifeflow-border);
            border-radius: 15px;
            background: var(--lifeflow-surface);
            box-shadow: 0 5px 18px rgba(23, 43, 59, .035);
        }
        .stButton > button, .stDownloadButton > button, .stFormSubmitButton > button {
            border-radius: 9px;
            font-weight: 650;
            min-height: 2.55rem;
            transition: transform .15s ease, box-shadow .15s ease;
        }
        .stButton > button:hover, .stDownloadButton > button:hover,
        .stFormSubmitButton > button:hover {
            transform: translateY(-1px);
            box-shadow: 0 5px 14px rgba(23, 43, 59, .10);
            border-color: var(--lifeflow-red);
        }
        button[kind="primary"], .stFormSubmitButton > button[kind="primary"] {
            background: var(--lifeflow-red);
            border-color: var(--lifeflow-red);
            color: #ffffff !important;
        }
        button[kind="primary"] * {
            color: #ffffff !important;
        }
        input, textarea, [data-baseweb="select"] > div {
            border-radius: 8px !important;
        }
        [data-testid="stDataFrame"] {
            border: 1px solid var(--lifeflow-border);
            border-radius: 12px;
            overflow: hidden;
        }
        [data-testid="stTabs"] button[role="tab"] { font-weight: 650; }
        .lifeflow-brand {
            color: var(--lifeflow-ink);
            font-size: 1.35rem;
            font-weight: 800;
            letter-spacing: -.04em;
            white-space: nowrap;
            padding-top: .2rem;
        }
        .lifeflow-brand span { color: var(--lifeflow-red); }
        .lifeflow-tagline {
            color: var(--lifeflow-muted);
            font-size: .78rem;
            margin-top: -.25rem;
        }
        .lifeflow-hero {
            background: linear-gradient(115deg, #fff5f5 0%, #fffafa 54%, #fff 100%);
            border: 1px solid #f4dddd;
            border-radius: 22px;
            padding: clamp(1.5rem, 4vw, 3.2rem);
            min-height: 300px;
            display: flex;
            align-items: center;
            box-shadow: 0 12px 32px rgba(118, 27, 38, .055);
        }
        .lifeflow-hero h1 {
            color: var(--lifeflow-ink);
            font-size: clamp(2.2rem, 5vw, 3.65rem);
            line-height: 1.03;
            margin: 0 0 1rem;
        }
        .lifeflow-hero h1 span { color: var(--lifeflow-red); }
        .lifeflow-hero p {
            max-width: 550px;
            color: #536678;
            font-size: 1rem;
            line-height: 1.7;
            margin-bottom: 0;
        }
        .lifeflow-art {
            text-align: center;
        }
        .lifeflow-art svg {
            width: min(100%, 340px);
            height: auto;
            filter: drop-shadow(0 12px 10px rgba(223, 38, 50, .14));
        }
        .lifeflow-section-title { margin: 1.8rem 0 .25rem; }
        .lifeflow-card-title { color: var(--lifeflow-ink); font-weight: 700; }
        .lifeflow-muted { color: var(--lifeflow-muted); font-size: .9rem; }
        @media (max-width: 700px) {
            [data-testid="stMainBlockContainer"] { padding: .8rem 1rem 2rem; }
            .lifeflow-hero { padding: 1.4rem; min-height: 0; }
            .lifeflow-art svg { width: min(78%, 240px); }
        }
        </style>
        """,
        unsafe_allow_html=True,
    )
    brand, account = st.columns([4, 2])
    with brand:
        st.markdown(
            '<div class="lifeflow-brand"><span>🩸</span> LifeFlow</div>'
            '<div class="lifeflow-tagline">Blood donor coordination</div>',
            unsafe_allow_html=True,
        )
    with account:
        if user:
            st.markdown(f"**{user['name']}** · {user['role'].title()}")
            if st.button("Sign out", use_container_width=True):
                st.session_state.pop("user_id", None)
                st.session_state.pop("navigation", None)
                st.rerun()
        else:
            st.caption("Self-reported information · Not clinical verification")

    selected = st.session_state.get("navigation", "Overview")
    navigation = [
        ("Home", "Overview"),
        ("Search donors", "Find donors"),
        ("Blood requests", "Active requests"),
        ("About", "Blood compatibility"),
    ]
    if user:
        navigation.append(("Dashboard", "Dashboard"))
        if user["role"] in ("recipient", "admin"):
            navigation.append(("Request blood", "Submit request"))
    else:
        navigation.append(("Sign in / Register", "Sign in / create account"))
    columns = st.columns(len(navigation))
    for column, (label, page) in zip(columns, navigation):
        column.button(
            label,
            key=f"navigation-{page}",
            type="primary" if selected == page else "secondary",
            use_container_width=True,
            on_click=_navigate,
            args=(page,),
        )
    st.divider()


def _overview(user: dict | None) -> None:
    copy, artwork = st.columns([1.25, 1], vertical_alignment="center")
    with copy:
        st.markdown(
            """
            <section class="lifeflow-hero">
              <div>
                <h1>Donate blood.<br><span>Save lives.</span></h1>
                <p>Connect with local donors, share availability, and coordinate blood requests.
                Every connection can make a difference.</p>
              </div>
            </section>
            """,
            unsafe_allow_html=True,
        )
        actions = st.columns(2)
        actions[0].button(
            "Find a donor",
            type="primary",
            use_container_width=True,
            on_click=_navigate,
            args=("Find donors",),
        )
        actions[1].button(
            "Request blood",
            use_container_width=True,
            on_click=_navigate,
            args=("Submit request" if user and user["role"] in ("recipient", "admin") else "Sign in / create account",),
        )
    with artwork:
        st.markdown(
            """
            <div class="lifeflow-art">
              <svg viewBox="0 0 320 300" role="img" aria-label="A blood drop held by caring hands">
                <path d="M92 271c-18-22-29-44-35-70l-9-34c-3-12 12-18 19-7l15 25-2-34c-1-12 15-15 19-3l11 35 5-24c3-12 18-10 19 2l1 28c10 14 14 30 14 48v34H92Z"
                  fill="#f3a18f"/>
                <path d="M228 271c18-22 29-44 35-70l9-34c3-12-12-18-19-7l-15 25 2-34c1-12-15-15-19-3l-11 35-5-24c-3-12-18-10-19 2l-1 28c-10 14-14 30-14 48v34h77Z"
                  fill="#f3a18f"/>
                <path d="M160 20c-18 38-66 89-66 137a66 66 0 0 0 132 0c0-48-48-99-66-137Z"
                  fill="#df2632"/>
                <circle cx="160" cy="158" r="31" fill="#fff"/>
                <path d="M132 160h17l8-15 11 28 9-17h11"
                  fill="none" stroke="#df2632" stroke-linecap="round" stroke-linejoin="round" stroke-width="5"/>
                <path d="m105 65 4 9 9 4-9 4-4 9-4-9-9-4 9-4 4-9Zm110 22 3 7 7 3-7 3-3 7-3-7-7-3 7-3 3-7Z"
                  fill="#df2632"/>
              </svg>
            </div>
            """,
            unsafe_allow_html=True,
        )
    st.markdown('<div class="lifeflow-section-title"></div>', unsafe_allow_html=True)
    st.subheader("A little help goes a long way")
    feature_columns = st.columns(4)
    for column, icon, title, description in (
        (feature_columns[0], "👥", "Join the community", "Register as a donor or requester."),
        (feature_columns[1], "🔎", "Find donors", "Search by blood group and location."),
        (feature_columns[2], "🛡️", "Privacy matters", "Personal contact details stay protected."),
        (feature_columns[3], "❤️", "Coordinate together", "Keep requests and responses organized."),
    ):
        with column:
            with st.container(border=True):
                st.markdown(f"### {icon}")
                st.markdown(f'<div class="lifeflow-card-title">{title}</div>', unsafe_allow_html=True)
                st.caption(description)
    st.markdown("### Community overview")
    requests = db.list_active_requests()
    available = db.search_donors(available_only=True)
    columns = st.columns(3)
    columns[0].metric("Open requests", len(requests))
    columns[1].metric("Recorded available profiles", len(available))
    columns[2].metric("Critical requests", sum(row["urgency"] == "Critical" for row in requests))
    if requests:
        st.markdown("#### Recent blood requests")
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "Blood": _blood(row["blood_group"]),
                        "Units": row["units_required"],
                        "Hospital": row["hospital_name"],
                        "City": row["city"],
                        "Urgency": row["urgency"],
                        "Status": row["status"],
                    }
                    for row in requests[:8]
                ]
            ),
            hide_index=True,
            use_container_width=True,
        )
    else:
        st.info("No active requests have been recorded yet.")
    st.warning(
        "Blood group compatibility and availability are informational only. "
        "A hospital blood bank must confirm eligibility, compatibility, and crossmatching."
    )


def _register() -> None:
    st.subheader("Create an account")
    role = st.radio("Account type", ("recipient", "donor"), horizontal=True, format_func=str.title)
    donor_data: dict = {}
    with st.form("register-form"):
        name = st.text_input("Full name", max_chars=100)
        email = st.text_input("Email", max_chars=254)
        phone = st.text_input("Phone number", max_chars=40)
        password = st.text_input("Password", type="password", help="Use at least 8 characters.")
        blood_group = st.selectbox("Blood group", db.BLOOD_GROUPS)
        city = st.text_input("City", max_chars=100)
        if role == "donor":
            st.markdown("##### Donor profile")
            age = st.number_input("Age", min_value=18, max_value=65, value=25)
            gender = st.selectbox("Gender", ("Not specified", "Female", "Male", "Other"))
            area = st.text_input("Neighborhood (optional)", max_chars=120)
            last_donated = st.date_input(
                "Last whole-blood donation date (optional)",
                value=None,
                min_value=date(1950, 1, 1),
                max_value=date.today(),
            )
            is_available = st.checkbox("I am currently willing to be contacted", value=False)
            emergency_ready = st.checkbox("I am willing to receive urgent coordination requests")
            weight_confirmed = st.checkbox("I will meet the donation center's minimum weight requirement.")
            health_confirmed = st.checkbox("I will complete the donation center's health screening.")
            tattoo_confirmed = st.checkbox("I will disclose recent tattoos or piercings during screening.")
            notes = st.text_area("Coordination notes (optional)", max_chars=500)
            donor_data = {
                "age": age,
                "gender": gender,
                "area": area,
                "last_donated": last_donated.isoformat() if last_donated else "",
                "is_available": is_available,
                "is_emergency_ready": emergency_ready,
                "weight_confirmed": weight_confirmed,
                "health_confirmed": health_confirmed,
                "recent_tattoo_confirmed": tattoo_confirmed,
                "notes": notes,
            }
        submitted = st.form_submit_button("Create account", type="primary", use_container_width=True)
    if submitted:
        try:
            user = db.register_user(
                name=name,
                email=email,
                password=password,
                role=role,
                blood_group=blood_group,
                city=city,
                phone=phone,
                donor_data=donor_data if role == "donor" else None,
            )
            st.session_state["user_id"] = user["id"]
            st.session_state.pop("navigation", None)
            st.success("Account created. Your profile is recorded and is not clinically verified.")
            st.rerun()
        except Exception as error:
            _show_error(error)


def _login() -> None:
    st.subheader("Sign in")
    with st.form("login-form"):
        email = st.text_input("Email address")
        password = st.text_input("Password", type="password")
        submitted = st.form_submit_button("Sign in", type="primary", use_container_width=True)
    if submitted:
        try:
            user = db.authenticate_user(email, password)
            st.session_state["user_id"] = user["id"]
            st.session_state.pop("navigation", None)
            st.success(f"Welcome back, {user['name']}.")
            st.rerun()
        except Exception as error:
            _show_error(error)


def _admin_setup() -> None:
    if db.admin_account_exists():
        return
    setup_key = os.environ.get("LIFEFLOW_ADMIN_SETUP_KEY", "")
    with st.expander("Initial administrator setup"):
        if not setup_key:
            st.warning("Set LIFEFLOW_ADMIN_SETUP_KEY in the process environment before creating an administrator.")
            return
        st.caption("One-time setup. Public registration cannot create administrator accounts.")
        with st.form("admin-setup-form"):
            name = st.text_input("Administrator name", max_chars=100)
            email = st.text_input("Administrator email", max_chars=254)
            password = st.text_input("Administrator password", type="password", help="At least 12 characters.")
            city = st.text_input("Organization or city", max_chars=100)
            phone = st.text_input("Phone (optional)", max_chars=40)
            submitted = st.form_submit_button("Create first administrator", type="primary")
        if submitted:
            try:
                user = db.create_initial_admin(
                    name=name,
                    email=email,
                    password=password,
                    city=city,
                    phone=phone,
                    setup_key=setup_key,
                )
                st.success(f"Administrator account created for {user['email']}. Sign in to continue.")
            except Exception as error:
                _show_error(error)


def _auth() -> None:
    st.subheader("Welcome to LifeFlow")
    st.caption("Join the community and help coordinate local blood donations.")
    auth_mode = st.radio(
        "Account access",
        ("Create account", "Sign in"),
        horizontal=True,
        label_visibility="collapsed",
        key="auth_mode",
    )
    if auth_mode == "Create account":
        _register()
    else:
        _login()
    _admin_setup()


def _donor_search(user: dict | None) -> None:
    st.subheader("Find donor profiles")
    st.caption("Profiles are self-reported. Direct donor contact details are not shown in public search.")
    with st.form("donor-search-form"):
        columns = st.columns([1, 1, 2])
        blood_group = columns[0].selectbox("Blood group", ("Any", *db.BLOOD_GROUPS))
        city = columns[1].text_input("City")
        search = columns[2].text_input("Name or neighborhood")
        filters = st.columns(2)
        available_only = filters[0].checkbox("Available only")
        emergency_only = filters[1].checkbox("Urgent coordination only")
        sort_by = st.selectbox("Sort by", ("availability", "city", "newest", "group"))
        submitted = st.form_submit_button("Search profiles", type="primary")
    if "donor_search" not in st.session_state:
        st.session_state["donor_search"] = {}
    if submitted:
        st.session_state["donor_search"] = {
            "blood_group": "" if blood_group == "Any" else blood_group,
            "city": city,
            "search": search,
            "available_only": available_only,
            "emergency_ready_only": emergency_only,
            "sort_by": sort_by,
        }
    results = db.search_donors(
        **st.session_state["donor_search"],
        viewer_role=user["role"] if user else None,
    )
    if not results:
        st.info("No profiles match those filters yet. Adjust the search or register a donor profile.")
        return
    st.caption(f"{len(results)} profile(s) found · contact details remain private")
    for start in range(0, len(results), 3):
        columns = st.columns(3)
        for column, donor in zip(columns, results[start : start + 3]):
            with column:
                with st.container(border=True):
                    name = donor["name"]
                    avatar, details = st.columns([1, 3])
                    avatar.markdown(f"### 👤")
                    details.markdown(f"**{name}**")
                    details.caption(f"{donor['blood_group']} · {donor['city']}")
                    st.markdown(
                        f"**Availability:** {'Available' if donor['is_available'] else 'Not available'}"
                    )
                    st.caption(
                        f"📍 {donor['area'] or 'Area not provided'} · "
                        f"Urgent requests: {'Yes' if donor['is_emergency_ready'] else 'No'}"
                    )
                    st.caption(f"{donor['availability_note']} · {donor['phone']}")


def _active_requests(user: dict | None) -> None:
    st.subheader("Active blood requests")
    with st.form("request-filter-form"):
        columns = st.columns(3)
        blood_group = columns[0].selectbox("Blood group", ("Any", *db.BLOOD_GROUPS), key="public_request_group")
        city = columns[1].text_input("City", key="public_request_city")
        urgency = columns[2].selectbox("Urgency", ("Any", *db.URGENCY_LEVELS), key="public_request_urgency")
        submitted = st.form_submit_button("Apply filters")
    filters = st.session_state.get("request_filters", {})
    if submitted:
        filters = {
            "blood_group": "" if blood_group == "Any" else blood_group,
            "city": city,
            "urgency": "" if urgency == "Any" else urgency,
        }
        st.session_state["request_filters"] = filters
    requests = db.list_active_requests(**filters)
    if not requests:
        st.info("No active requests match this search.")
        return
    st.dataframe(
        pd.DataFrame(
            [
                {
                    "Request": request["id"],
                    "Blood": _blood(request["blood_group"]),
                    "Units": request["units_required"],
                    "Hospital": request["hospital_name"],
                    "City": request["city"],
                    "Urgency": request["urgency"],
                    "Status": request["status"],
                    "Recorded": request["created_at"],
                }
                for request in requests
            ]
        ),
        hide_index=True,
        use_container_width=True,
    )
    if user and user["role"] == "donor":
        st.markdown("#### Coordinate a response")
        eligible = db.list_donor_requests(user["id"])
        if not eligible:
            st.info("No active requests match your recorded blood group at this time.")
        for request in eligible:
            with st.container(border=True):
                st.markdown(
                    f"**{_blood(request['blood_group'])} · {request['units_required']} unit(s)**  "
                    f"\n{request['hospital_name']} · {request['city']} · {request['urgency']}"
                )
                with st.form(f"respond-public-{request['id']}"):
                    message = st.text_input("Message for requester", max_chars=500)
                    phone = st.text_input("Phone for this coordination", value=user["phone"], max_chars=40)
                    arrival = st.text_input("Estimated arrival (optional)", max_chars=80)
                    sent = st.form_submit_button("I can coordinate", type="primary")
                if sent:
                    try:
                        db.respond_to_request(
                            request["id"],
                            donor_user_id=user["id"],
                            message=message,
                            contact_phone=phone,
                            estimated_arrival=arrival,
                        )
                        st.success("Response recorded. The request owner can now view your coordination details.")
                        st.rerun()
                    except Exception as error:
                        _show_error(error)
    elif not user:
        st.caption("Sign in as a donor to respond. Contact details are shared only after a response.")


def _request_form(user: dict) -> None:
    st.subheader("Submit a blood request")
    st.caption("Only you and administrators can view patient and requester contact details.")
    with st.form("create-request-form"):
        patient_name = st.text_input("Patient name", max_chars=100)
        fields = st.columns(3)
        patient_age = fields[0].number_input("Patient age (optional)", min_value=0, max_value=120, value=None, step=1)
        gender = fields[1].selectbox("Gender", ("Not specified", "Female", "Male", "Other"))
        blood_group = fields[2].selectbox("Blood group needed", db.BLOOD_GROUPS)
        units = st.number_input("Units required", min_value=1, max_value=20, value=1, step=1)
        hospital_name = st.text_input("Hospital name", max_chars=150)
        hospital_address = st.text_input("Hospital address", max_chars=250)
        city = st.text_input("City", value=user["city"], max_chars=100)
        ward_bed = st.text_input("Ward or bed (optional)", max_chars=120)
        urgency = st.select_slider("Urgency", options=db.URGENCY_LEVELS, value="Critical")
        deadline = st.text_input("Needed by (optional)", value="Within 2-4 hours", max_chars=80)
        contact = st.text_input("Contact person", value=user["name"], max_chars=100)
        phone = st.text_input("Contact phone", value=user["phone"], max_chars=40)
        relationship = st.text_input("Relationship to patient (optional)", max_chars=80)
        doctor = st.text_input("Attending doctor (optional)", max_chars=100)
        reason = st.text_area("Reason for request (optional)", max_chars=300)
        notes = st.text_area("Coordination notes (optional)", max_chars=500)
        submitted = st.form_submit_button("Submit request", type="primary", use_container_width=True)
    if submitted:
        try:
            request = db.create_blood_request(
                user["id"],
                patient_name=patient_name,
                patient_age=patient_age,
                gender=gender,
                blood_group=blood_group,
                units_required=units,
                hospital_name=hospital_name,
                hospital_address=hospital_address,
                city=city,
                ward_bed=ward_bed,
                urgency=urgency,
                urgency_deadline=deadline,
                contact_person=contact,
                contact_phone=phone,
                relationship=relationship,
                doctor_name=doctor,
                medical_reason=reason,
                notes=notes,
            )
            st.success(f"Request {request['id']} was recorded with status Pending.")
            st.info("No SMS or external dispatch service is configured. Coordinate directly with the hospital blood bank.")
        except Exception as error:
            _show_error(error)


def _request_row(request: dict) -> dict:
    return {
        "Request": request["id"],
        "Patient": request["patient_name"],
        "Blood": _blood(request["blood_group"]),
        "Units": request["units_required"],
        "Hospital": request["hospital_name"],
        "City": request["city"],
        "Urgency": request["urgency"],
        "Status": request["status"],
        "Contact": request["contact_person"],
        "Phone": request["contact_phone"],
        "Created": request["created_at"],
    }


def _donor_dashboard(user: dict) -> None:
    st.subheader("Donor dashboard")
    try:
        profile = db.get_donor_profile(user["id"])
    except db.NotFoundError:
        st.info("Complete donor registration to use your donor dashboard.")
        return
    requests = db.list_donor_requests(user["id"])
    responses = db.list_my_responses(user["id"])
    columns = st.columns(3)
    columns[0].metric("Blood group", profile["blood_group"])
    columns[1].metric("Recorded donations", profile["donation_count"])
    columns[2].metric("Self-reported availability", "Available" if profile["is_available"] else "Unavailable")
    st.caption("Donor availability and eligibility are self-reported. Donation centers make clinical decisions.")
    with st.expander("Manage donor profile"):
        with st.form("update-donor-profile"):
            name = st.text_input("Full name", value=user["name"], max_chars=100)
            st.text_input("Email", value=user["email"], disabled=True)
            phone = st.text_input("Phone", value=user["phone"], max_chars=40)
            columns = st.columns(2)
            blood_group = columns[0].selectbox(
                "Blood group", db.BLOOD_GROUPS, index=db.BLOOD_GROUPS.index(profile["blood_group"])
            )
            city = columns[1].text_input("City", value=profile["city"], max_chars=100)
            area = st.text_input("Neighborhood", value=profile["area"], max_chars=120)
            age = st.number_input("Age", min_value=18, max_value=65, value=profile["age"])
            genders = ("Not specified", "Female", "Male", "Other")
            gender = st.selectbox("Gender", genders, index=genders.index(profile["gender"]) if profile["gender"] in genders else 0)
            donated = st.date_input(
                "Last donation date",
                value=date.fromisoformat(profile["last_donated"]) if profile["last_donated"] else None,
                min_value=date(1950, 1, 1),
                max_value=date.today(),
            )
            available = st.checkbox("I am currently willing to be contacted", value=bool(profile["is_available"]))
            emergency = st.checkbox("I am willing to receive urgent coordination requests", value=bool(profile["is_emergency_ready"]))
            notes = st.text_area("Coordination notes", value=profile["notes"], max_chars=500)
            saved = st.form_submit_button("Save profile")
        if saved:
            try:
                db.update_user_profile(user["id"], name=name, city=city, phone=phone, blood_group=blood_group)
                db.update_donor_profile(
                    user["id"],
                    blood_group=blood_group,
                    city=city,
                    area=area,
                    age=age,
                    gender=gender,
                    last_donated=donated.isoformat() if donated else "",
                    is_available=available,
                    is_emergency_ready=emergency,
                    notes=notes,
                    phone=phone,
                )
                st.success("Donor profile updated.")
                st.rerun()
            except Exception as error:
                _show_error(error)
    if requests:
        st.markdown("#### Compatible active requests")
        st.caption("Suggestions use recorded blood group only; they are not clinical matches.")
    else:
        st.info("No active requests currently match your recorded blood group.")
    for request in requests:
        with st.container(border=True):
            st.markdown(
                f"**{_blood(request['blood_group'])} · {request['units_required']} unit(s)**  "
                f"\n{request['hospital_name']} · {request['city']} · {request['urgency']} · {request['status']}"
            )
            with st.form(f"respond-dashboard-{request['id']}"):
                message = st.text_input("Message to requester", max_chars=500)
                phone = st.text_input("Contact phone", value=user["phone"], max_chars=40)
                arrival = st.text_input("Estimated arrival (optional)", max_chars=80)
                submitted = st.form_submit_button("I can coordinate", type="primary")
            if submitted:
                try:
                    db.respond_to_request(
                        request["id"],
                        donor_user_id=user["id"],
                        message=message,
                        contact_phone=phone,
                        estimated_arrival=arrival,
                    )
                    st.success("Your response was recorded and shared with the request owner.")
                    st.rerun()
                except Exception as error:
                    _show_error(error)
    if responses:
        st.markdown("#### Response history")
        st.dataframe(pd.DataFrame(responses), hide_index=True, use_container_width=True)
        choices = {f"{item['request_id']} · {item['response_status']}": item["id"] for item in responses}
        with st.form("response-status-form"):
            selected = st.selectbox("Update a response", tuple(choices))
            status = st.selectbox("Response status", db.RESPONSE_STATUSES)
            submitted = st.form_submit_button("Update response")
        if submitted:
            try:
                db.update_response_status(choices[selected], status, user_id=user["id"])
                st.success("Response status updated.")
                st.rerun()
            except Exception as error:
                _show_error(error)


def _recipient_dashboard(user: dict) -> None:
    st.subheader("Requester dashboard")
    requests = db.list_user_requests(user["id"])
    if not requests:
        st.info("No requests have been submitted from this account.")
        return
    status_filter = st.selectbox("Filter requests", ("All", *db.REQUEST_STATUSES))
    visible = requests if status_filter == "All" else [row for row in requests if row["status"] == status_filter]
    st.dataframe(pd.DataFrame([_request_row(row) for row in visible]), hide_index=True, use_container_width=True)
    for request in visible:
        with st.expander(f"{request['id']} · {request['patient_name']} · {request['status']}"):
            st.write(f"**Contact:** {request['contact_person']} · {request['contact_phone']}")
            st.write(f"**Hospital:** {request['hospital_name']}, {request['hospital_address']}")
            st.write(f"**Ward:** {request['ward_bed'] or 'Not provided'} · **Deadline:** {request['urgency_deadline'] or 'Not provided'}")
            if request["medical_reason"]:
                st.write(f"**Reason:** {request['medical_reason']}")
            if request["responder_name"]:
                st.write(f"**Donor response:** {request['responder_name']}")
            candidates = db.find_matching_donors(request["id"], user_id=user["id"])
            st.caption(f"{len(candidates)} recorded candidate profile(s), using informational ABO/Rh rules and a 56-day recorded donation interval.")
            if candidates:
                st.dataframe(
                    pd.DataFrame(
                        [
                            {
                                "Donor": f"{item['name'].split()[0][0]}. {item['name'].split()[-1]}",
                                "Blood group": item["blood_group"],
                                "City": item["city"],
                                "Availability": item["availability_note"],
                            }
                            for item in candidates
                        ]
                    ),
                    hide_index=True,
                    use_container_width=True,
                )
            responses = db.get_request_responses(request["id"], user_id=user["id"])
            if responses:
                st.markdown("**Donor coordination responses**")
                st.dataframe(pd.DataFrame(responses), hide_index=True, use_container_width=True)
            with st.form(f"request-status-{request['id']}"):
                status = st.selectbox(
                    "Request status",
                    db.REQUEST_STATUSES,
                    index=db.REQUEST_STATUSES.index(request["status"]),
                    key=f"status-select-{request['id']}",
                )
                submitted = st.form_submit_button("Save status")
            if submitted:
                try:
                    db.update_request_status(request["id"], status, user_id=user["id"])
                    st.success("Request status updated.")
                    st.rerun()
                except Exception as error:
                    _show_error(error)


def _admin_dashboard(user: dict) -> None:
    st.subheader("Administrator dashboard")
    try:
        stats = db.get_admin_stats(user["id"])
    except Exception as error:
        _show_error(error)
        return
    columns = st.columns(4)
    columns[0].metric("Users", stats["total_users"])
    columns[1].metric("Donor profiles", stats["total_donors"], f"{stats['available_donors']} self-reported available")
    columns[2].metric("Active requests", stats["active_requests"])
    columns[3].metric("Fulfilled", stats["fulfilled_requests"], f"{stats['fulfillment_rate']}% of recorded requests")
    st.caption("Availability, compatibility, and request details are not clinically verified.")
    request_tab, donor_tab, user_tab, inventory_tab, report_tab = st.tabs(
        ("Requests", "Donors", "Users", "Supply & demand", "Reports")
    )
    with request_tab:
        search = st.text_input("Search requests", key="admin_request_search")
        selected_status = st.selectbox("Request status", ("All", *db.REQUEST_STATUSES), key="admin_request_status")
        requests = db.list_admin_requests(
            user["id"], search=search, status="" if selected_status == "All" else selected_status
        )
        if not requests:
            st.info("No requests match this filter.")
        else:
            st.dataframe(pd.DataFrame([_request_row(row) for row in requests]), hide_index=True, use_container_width=True)
            choices = {f"{row['id']} · {row['patient_name']} · {row['status']}": row for row in requests}
            with st.form("admin-request-status-form"):
                selected = st.selectbox("Select request", tuple(choices))
                status = st.selectbox("Set status", db.REQUEST_STATUSES)
                submitted = st.form_submit_button("Update request")
            if submitted:
                try:
                    db.update_request_status(choices[selected]["id"], status, user_id=user["id"])
                    st.success("Request status updated.")
                    st.rerun()
                except Exception as error:
                    _show_error(error)
            with st.form("admin-delete-request-form"):
                selected = st.selectbox("Request to remove", tuple(choices), key="admin_delete_request_select")
                confirmed = st.checkbox("I understand this permanently deletes the request and its responses.")
                submitted = st.form_submit_button("Delete request")
            if submitted:
                if not confirmed:
                    st.error("Confirm permanent removal before continuing.")
                else:
                    try:
                        db.delete_blood_request(user["id"], choices[selected]["id"])
                        st.success("Request and associated responses deleted.")
                        st.rerun()
                    except Exception as error:
                        _show_error(error)
    with donor_tab:
        search = st.text_input("Search donors", key="admin_donor_search")
        donors = db.list_admin_donors(user["id"], search=search)
        if donors:
            st.dataframe(pd.DataFrame(donors), hide_index=True, use_container_width=True)
            choices = {f"{item['name']} · {item['blood_group']} · {item['city']}": item for item in donors}
            with st.form("admin-delete-donor-form"):
                selected = st.selectbox("Donor profile to remove", tuple(choices))
                confirmed = st.checkbox("I understand this removes the profile, not the user account.")
                submitted = st.form_submit_button("Remove donor profile")
            if submitted:
                if not confirmed:
                    st.error("Confirm removal before continuing.")
                else:
                    try:
                        db.delete_donor_profile(user["id"], choices[selected]["id"])
                        st.success("Donor profile removed.")
                        st.rerun()
                    except Exception as error:
                        _show_error(error)
        else:
            st.info("No donor profiles match this filter.")
    with user_tab:
        search = st.text_input("Search users", key="admin_user_search")
        role = st.selectbox("Role", ("All", *db.ROLES), key="admin_user_role")
        users = db.list_admin_users(user["id"], search=search, role="" if role == "All" else role)
        if users:
            st.dataframe(pd.DataFrame(users), hide_index=True, use_container_width=True)
            choices = {f"{row['name']} · {row['email']} · {row['role']}": row for row in users if row["id"] != user["id"]}
            if choices:
                with st.form("admin-suspension-form"):
                    selected = st.selectbox("Account", tuple(choices))
                    suspended = st.checkbox("Suspend account", value=bool(choices[selected]["is_suspended"]), key="suspend_checkbox")
                    submitted = st.form_submit_button("Save account access")
                if submitted:
                    try:
                        db.set_user_suspension(user["id"], choices[selected]["id"], suspended)
                        st.success("Account access updated.")
                        st.rerun()
                    except Exception as error:
                        _show_error(error)
        else:
            st.info("No accounts match this filter.")
    with inventory_tab:
        st.markdown("**Recorded donor profiles versus open request units by requested blood group.**")
        st.dataframe(pd.DataFrame(stats["inventory"]), hide_index=True, use_container_width=True)
        st.caption("This is not a clinical inventory or assurance of available blood units.")
    with report_tab:
        report = db.build_admin_report(user["id"])
        st.download_button(
            "Download JSON report",
            data=json.dumps(report, indent=2, ensure_ascii=False),
            file_name="lifeflow-report.json",
            mime="application/json",
            type="primary",
        )
        st.download_button(
            "Download request CSV",
            data=pd.DataFrame(report["requests"]).to_csv(index=False),
            file_name="lifeflow-requests.csv",
            mime="text/csv",
        )
        st.json(report, expanded=False)


def _compatibility() -> None:
    st.subheader("About LifeFlow")
    st.write(
        "LifeFlow helps people discover self-reported donor availability and coordinate blood requests. "
        "It does not verify identities, hospitals, blood types, or medical eligibility."
    )
    st.subheader("Blood compatibility reference")
    group = st.selectbox("Select recipient blood group", db.BLOOD_GROUPS)
    st.markdown("**Recorded donor groups that may be considered under basic ABO/Rh rules:**")
    st.write(", ".join(db._COMPATIBLE_DONOR_GROUPS[group]))
    st.markdown("**Recipients to whom this group may donate under basic ABO/Rh rules:**")
    st.write(", ".join(candidate for candidate in db.BLOOD_GROUPS if group in db._DONATE_TO[candidate]))
    st.warning("Educational only. This does not account for crossmatching, antibodies, products, or clinical judgment.")


def main() -> None:
    user = _current_user()
    _header(user)
    selected = st.session_state.get("navigation", "Overview")
    if selected == "Overview":
        _overview(user)
    elif selected == "Find donors":
        _donor_search(user)
    elif selected == "Active requests":
        _active_requests(user)
    elif selected == "Blood compatibility":
        _compatibility()
    elif selected == "Sign in / create account":
        _auth()
    elif selected == "Submit request" and user and user["role"] in ("recipient", "admin"):
        _request_form(user)
    elif selected == "Dashboard" and user:
        if user["role"] == "donor":
            _donor_dashboard(user)
        elif user["role"] == "recipient":
            _recipient_dashboard(user)
        elif user["role"] == "admin":
            _admin_dashboard(user)


if __name__ == "__main__":
    main()
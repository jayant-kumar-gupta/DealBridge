from datetime import datetime, timedelta, timezone

from sqlmodel import select

from app.core.rate_limit import rate_limiter
from app.models.database import OTPVerification


def test_register_and_login_flow(client):
    res = client.post(
        "/api/v1/login/register",
        json={
            "email": "newuser@example.com",
            "phone": "9123456789",
            "password": "StrongPass1!",
            "name": "Jayant Gupta",
        },
    )
    assert res.status_code == 201
    user = res.json()["user"]
    assert user["email"] == "newuser@example.com"
    assert user["name"] == "Jayant Gupta"
    assert user["role"] == "user"

    dup = client.post(
        "/api/v1/login/register",
        json={
            "email": "newuser@example.com",
            "phone": "9123456780",
            "password": "StrongPass1!",
        },
    )
    assert dup.status_code == 409

    weak = client.post(
        "/api/v1/login/register",
        json={
            "email": "weak@example.com",
            "phone": "9123456781",
            "password": "weak",
        },
    )
    assert weak.status_code == 406

    login_json = client.post(
        "/api/v1/login/",
        json={"username": "newuser@example.com", "password": "StrongPass1!"},
    )
    assert login_json.status_code == 200
    assert login_json.json()["token_type"] == "bearer"
    assert login_json.json()["access_token"]

    login_form = client.post(
        "/api/v1/login/",
        data={"username": "9123456789", "password": "StrongPass1!"},
    )
    assert login_form.status_code == 200

    bad_login = client.post(
        "/api/v1/login/",
        json={"username": "newuser@example.com", "password": "WrongPassword1!"},
    )
    assert bad_login.status_code == 401


def test_user_lookup_requires_owner_or_admin(
    client, regular_user, second_user, user_headers, admin_headers
):
    unauth = client.get(f"/api/v1/login/{regular_user.id}")
    assert unauth.status_code == 401

    own = client.get(f"/api/v1/login/{regular_user.id}", headers=user_headers)
    assert own.status_code == 200
    assert own.json()["email"] == regular_user.email

    other = client.get(f"/api/v1/login/{second_user.id}", headers=user_headers)
    assert other.status_code == 403

    admin = client.get(f"/api/v1/login/{second_user.id}", headers=admin_headers)
    assert admin.status_code == 200


def test_register_admin_requires_admin(client, user_headers, admin_headers):
    forbidden = client.post(
        "/api/v1/login/register-admin",
        headers=user_headers,
        json={"phone": "9888888881", "email": "a2@example.com", "password": "StrongPass1!"},
    )
    assert forbidden.status_code == 403

    created = client.post(
        "/api/v1/login/register-admin",
        headers=admin_headers,
        json={"phone": "9888888881", "email": "a2@example.com", "password": "StrongPass1!"},
    )
    assert created.status_code == 201
    assert created.json()["user"]["is_admin"] is True


def test_otp_reset_requires_verify_step_and_enforces_single_use(client, regular_user, monkeypatch):
    monkeypatch.setenv("DEMO_MODE", "true")
    otp_req = client.post("/api/v1/login/forgot-password/otp", json={"identifier": regular_user.email})
    assert otp_req.status_code == 200
    otp_code = otp_req.json()["demo_otp"]

    # Skipping /forgot-password/verify must be rejected
    bypass = client.put(
        "/api/v1/login/reset-password",
        json={
            "identifier": regular_user.email,
            "otp": otp_code,
            "new_password": "NewStrongPass1!",
        },
    )
    assert bypass.status_code == 400

    # Verify step succeeds once
    verify_res = client.post(
        "/api/v1/login/forgot-password/verify",
        json={"identifier": regular_user.email, "otp": otp_code},
    )
    assert verify_res.status_code == 200

    # Re-verifying the same OTP is blocked
    reverify = client.post(
        "/api/v1/login/forgot-password/verify",
        json={"identifier": regular_user.email, "otp": otp_code},
    )
    assert reverify.status_code == 400

    # Now password reset succeeds
    reset_res = client.put(
        "/api/v1/login/reset-password",
        json={
            "identifier": regular_user.email,
            "otp": otp_code,
            "new_password": "NewStrongPass1!",
        },
    )
    assert reset_res.status_code == 200

    # Cannot reuse OTP after reset
    reuse = client.put(
        "/api/v1/login/reset-password",
        json={
            "identifier": regular_user.email,
            "otp": otp_code,
            "new_password": "AnotherPass1!",
        },
    )
    assert reuse.status_code == 408

    # Login succeeds only with the new password
    assert (
        client.post(
            "/api/v1/login/",
            json={"username": regular_user.email, "password": "NewStrongPass1!"},
        ).status_code
        == 200
    )


def test_otp_demo_mode_disabled_hides_demo_otp(client, regular_user, monkeypatch):
    monkeypatch.setenv("DEMO_MODE", "false")
    res = client.post("/api/v1/login/forgot-password/otp", json={"identifier": regular_user.email})
    assert res.status_code == 200
    assert "demo_otp" not in res.json()


def test_otp_expiry_and_attempt_limit(client, session, regular_user, monkeypatch):
    monkeypatch.setenv("DEMO_MODE", "true")
    res = client.post("/api/v1/login/forgot-password/otp", json={"identifier": regular_user.email})
    assert res.status_code == 200

    # 5 wrong attempts invalidate and delete the OTP
    for i in range(4):
        bad = client.post(
            "/api/v1/login/forgot-password/verify",
            json={"identifier": regular_user.email, "otp": "000000"},
        )
        assert bad.status_code == 409
        assert f"Attempts remaining: {4 - i}" in bad.json()["detail"]

    fifth = client.post(
        "/api/v1/login/forgot-password/verify",
        json={"identifier": regular_user.email, "otp": "000000"},
    )
    assert fifth.status_code == 406

    # Generate another OTP and backdate it past 10 minutes
    res2 = client.post("/api/v1/login/forgot-password/otp", json={"identifier": regular_user.email})
    otp_code = res2.json()["demo_otp"]
    otp_row = session.exec(
        select(OTPVerification).where(OTPVerification.user_id == regular_user.id)
    ).first()
    otp_row.created_at = datetime.now(timezone.utc) - timedelta(minutes=11)
    session.add(otp_row)
    session.commit()

    expired = client.post(
        "/api/v1/login/forgot-password/verify",
        json={"identifier": regular_user.email, "otp": otp_code},
    )
    assert expired.status_code == 408


def test_rate_limiting_blocks_excessive_otp_requests(client, regular_user, monkeypatch):
    monkeypatch.setenv("RATE_LIMIT_ENABLED", "true")
    rate_limiter.clear()

    for _ in range(5):
        res = client.post(
            "/api/v1/login/forgot-password/otp",
            json={"identifier": regular_user.email},
        )
        assert res.status_code == 200

    blocked = client.post(
        "/api/v1/login/forgot-password/otp",
        json={"identifier": regular_user.email},
    )
    assert blocked.status_code == 429
    assert "Retry-After" in blocked.headers


def test_rate_limiting_blocks_excessive_login_attempts(client, regular_user, monkeypatch):
    monkeypatch.setenv("RATE_LIMIT_ENABLED", "true")
    rate_limiter.clear()

    for _ in range(15):
        res = client.post(
            "/api/v1/login/",
            json={"username": regular_user.email, "password": "WrongPassword1!"},
        )
        assert res.status_code == 401

    blocked = client.post(
        "/api/v1/login/",
        json={"username": regular_user.email, "password": "WrongPassword1!"},
    )
    assert blocked.status_code == 429
    assert "Retry-After" in blocked.headers

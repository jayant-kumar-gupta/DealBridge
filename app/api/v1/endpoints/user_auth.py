from typing import Annotated, List
from fastapi import APIRouter, HTTPException, status, Depends, Request, Query, Response
from sqlmodel import func, select
from app.schemas.users import UserRegister, UserLoginResponse, AdminRegister, UserRead, UserUpdate, ForgotPasswordRequest, VerifyOTPRequest, ResetPasswordRequest
from app.core.config import settings
from app.core.database import SessionDep
from app.core.rate_limit import rate_limit
from app.models.database import User, OTPVerification
from app.core.utils import hash, verify, create_access_token, get_current_user, require_admin
from fastapi import BackgroundTasks
import os
import secrets
from datetime import datetime, timezone, timedelta

router = APIRouter(prefix="/login", tags=["Login & Authentication"])

def create_otp():
    # secrets.randbelow(900000) generates a number from 0 to 899999
    # Adding 100000 shifts the range perfectly to [100000, 999999]
    code = 100000 + secrets.randbelow(900000)
    return str(code)

def check_otp_expiry(otp: OTPVerification, session: SessionDep):
    created_at = otp.created_at.replace(tzinfo=timezone.utc) if otp.created_at.tzinfo is None else otp.created_at
    if datetime.now(timezone.utc) - created_at > timedelta(minutes=10):
        session.delete(otp)
        session.commit()
        raise HTTPException(status_code=status.HTTP_408_REQUEST_TIMEOUT, detail="OTP expired. Try generating a new one.")

def is_strong_password(password: str) -> bool:
    count = 0
    contains_lower = False
    contains_upper = False
    contains_digit = False
    contains_special = False

    for ch in password:
        if ch.isupper():
            contains_upper = True
        elif ch.islower():
            contains_lower = True
        elif ch.isnumeric():
            contains_digit = True
        else:
            contains_special = True

        count += 1

    if contains_lower and contains_upper and contains_digit and contains_special and count >= 8:
        return True
    return False

def _is_demo_mode() -> bool:
    raw = os.getenv("DEMO_MODE")
    if raw is not None:
        return raw.strip().lower() in ("1", "true", "yes")
    return settings.DEMO_MODE


def send_otp(otp: str, phone: str = "", email: str = ""):
    # In demo/development mode: print to console; in production integrate Twilio or AWS SNS
    if _is_demo_mode():
        target = phone if phone else email
        print(f"OTP for Password Reset ({target}): {otp}")


def build_user_read(user: User) -> UserRead:
    full_name = f"{user.firstname or ''} {user.lastname or ''}".strip()
    if not full_name:
        full_name = user.email.split("@")[0] if user.email else "User"
    role = "admin" if user.is_admin else "user"
    join_date_str = user.join_date.strftime("%b %Y") if user.join_date else "Jan 2026"
    return UserRead(
        id=user.id,
        email=user.email,
        phone=user.phone,
        firstname=user.firstname,
        lastname=user.lastname,
        name=full_name,
        is_admin=user.is_admin,
        role=role,
        join_date=user.join_date,
        joinDate=join_date_str,
        avatar=None,
    )


@router.post(
    "/",
    response_model=UserLoginResponse,
    openapi_extra={
        "requestBody": {
            "content": {
                "application/json": {
                    "schema": {
                        "type": "object",
                        "properties": {
                            "username": {"type": "string", "example": "abc@gmail.com"},
                            "password": {"type": "string", "example": "yourpassword"}
                        },
                        "required": ["password"]
                    }
                },
                "application/x-www-form-urlencoded": {
                    "schema": {
                        "type": "object",
                        "properties": {
                            "username": {"type": "string"},
                            "password": {"type": "string"}
                        },
                        "required": ["username", "password"]
                    }
                }
            }
        }
    }
)
async def user_login(
    request: Request,
    session: SessionDep,
    _: None = Depends(rate_limit("login", max_requests=15, window_seconds=60)),
):
    username = None
    password = None

    content_type = request.headers.get("content-type", "")
    if "application/json" in content_type:
        try:
            body = await request.json()
            username = body.get("username") or body.get("email") or body.get("phone")
            password = body.get("password")
        except Exception:
            pass
    elif "application/x-www-form-urlencoded" in content_type or "multipart/form-data" in content_type:
        form = await request.form()
        username = form.get("username") or form.get("email") or form.get("phone")
        password = form.get("password")
    else:
        try:
            body = await request.json()
            username = body.get("username") or body.get("email") or body.get("phone")
            password = body.get("password")
        except Exception:
            form = await request.form()
            username = form.get("username") or form.get("email") or form.get("phone")
            password = form.get("password")

    if not username or not password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Username/Email and password are required"
        )

    statement = select(User).where((User.email == str(username).strip()) | (User.phone == str(username).strip()))
    database_user = session.exec(statement).first()

    if not database_user or not verify(password, database_user.password):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid Credentials")

    user_data = build_user_read(database_user)
    access_token = create_access_token({
        "user_id": database_user.id,
        "user_email": database_user.email,
        "role": user_data.role,
    })
    return {
        "access_token": access_token,
        "token_type": "bearer",
        "user": user_data,
    }


@router.get("/me", response_model=UserRead)
def get_current_user_profile(current_user: User = Depends(get_current_user)):
    return build_user_read(current_user)

@router.get("/users", response_model=List[UserRead])
async def get_all_users(
    session: SessionDep,
    response: Response,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
    current_user: User = Depends(require_admin),
    ):
    total = session.exec(select(func.count()).select_from(User)).one()
    response.headers["X-Total-Count"] = str(total)
    users = session.exec(select(User).offset(offset).limit(limit)).all()
    if not users:
        return []
    return [build_user_read(user) for user in users]

@router.put("/me", response_model=UserRead)
def update_current_user_profile(
    user_update: UserUpdate,
    session: SessionDep,
    current_user: User = Depends(get_current_user),
):
    if user_update.name and not user_update.firstname:
        parts = user_update.name.strip().split(" ", 1)
        user_update.firstname = parts[0]
        user_update.lastname = parts[1] if len(parts) > 1 else None

    if user_update.firstname is not None:
        current_user.firstname = user_update.firstname
    if user_update.lastname is not None:
        current_user.lastname = user_update.lastname
    if user_update.email is not None and user_update.email != current_user.email:
        existing_email = session.exec(
            select(User).where(User.email == user_update.email, User.id != current_user.id)
        ).first()
        if existing_email:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email is already registered. Try logging in to that email.")
        current_user.email = user_update.email
    if user_update.phone is not None and user_update.phone != current_user.phone:
        existing_phone = session.exec(
            select(User).where(User.phone == user_update.phone, User.id != current_user.id)
        ).first()
        if existing_phone:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Phone No. is already registered")
        current_user.phone = user_update.phone

    session.add(current_user)
    session.commit()
    session.refresh(current_user)
    return build_user_read(current_user)


@router.get("/{user_id}", response_model=UserRead)
def get_user_by_id(
    user_id: int,
    session: SessionDep,
    current_user: User = Depends(get_current_user),
):
    if current_user.id != user_id and not current_user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authorized to view this user's profile.",
        )
    user = session.get(User, user_id)
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    return build_user_read(user)


@router.delete("/users/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_user_by_id(
    user_id: int,
    session: SessionDep,
    current_admin: User = Depends(require_admin),
):
    if current_admin.id == user_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="You cannot delete your own account.",
        )
    user = session.get(User, user_id)
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    session.delete(user)
    session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/register", status_code=status.HTTP_201_CREATED)
def create_user(user_credentials: UserRegister, session: SessionDep):
    statement = select(User).where(User.phone == user_credentials.phone)
    existing_user = session.exec(statement).first()
    if existing_user:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Phone No. is already registered")

    if user_credentials.email:
        email_stmt = select(User).where(User.email == user_credentials.email)
        existing_email = session.exec(email_stmt).first()
        if existing_email:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email is already registered")

    firstname = user_credentials.firstname
    lastname = user_credentials.lastname
    if not firstname and user_credentials.name:
        parts = user_credentials.name.strip().split(" ", 1)
        firstname = parts[0]
        lastname = parts[1] if len(parts) > 1 else None

    if not is_strong_password(user_credentials.password):
        raise HTTPException(status_code=status.HTTP_406_NOT_ACCEPTABLE, detail="Password is not strong!")

    user = User(
        phone=user_credentials.phone,
        email=user_credentials.email,
        password=hash(user_credentials.password),
        firstname=firstname,
        lastname=lastname,
    )

    session.add(user)
    session.commit()
    session.refresh(user)

    return {"message": "Successfully registered", "user": build_user_read(user)}


@router.post("/register-admin", status_code=status.HTTP_201_CREATED)
def create_admin(session: SessionDep, admin_credentials: AdminRegister, current_admin: User = Depends(require_admin)):
    statement = select(User).where(User.phone == admin_credentials.phone)
    existing_admin = session.exec(statement).first()

    if existing_admin:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Phone No. is already registered")

    if admin_credentials.email:
        email_stmt = select(User).where(User.email == admin_credentials.email)
        existing_email = session.exec(email_stmt).first()
        if existing_email:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email is already registered")

    if not is_strong_password(admin_credentials.password):
        raise HTTPException(status_code=status.HTTP_406_NOT_ACCEPTABLE, detail="Password is not strong!")

    admin = User(
        phone=admin_credentials.phone,
        email=admin_credentials.email,
        password=hash(admin_credentials.password),
        is_admin=True,
    )

    session.add(admin)
    session.commit()
    session.refresh(admin)

    return {"message": "Admin Registered successfully", "user": build_user_read(admin)}

@router.put("/reset-password")
async def reset_password(
    details: ResetPasswordRequest,
    session: SessionDep,
    _: None = Depends(rate_limit("otp_reset", max_requests=10, window_seconds=300)),
):
    identifier = details.identifier.strip()
    if "@" in identifier:
        user = session.exec(select(User).where(User.email == identifier)).first()
    else:
        user = session.exec(select(User).where(User.phone == identifier)).first()

    if not user:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid or expired OTP.")

    otp = session.exec(select(OTPVerification).where(OTPVerification.user_id == user.id)).first()
    if not otp:
        raise HTTPException(status_code=status.HTTP_408_REQUEST_TIMEOUT, detail="OTP expired or not found. Try generating a new one.")

    check_otp_expiry(otp, session)

    if not otp.is_used:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Please verify your OTP before resetting password.",
        )

    if verify(details.otp, otp.otp):
        if not is_strong_password(details.new_password):
            raise HTTPException(status_code=status.HTTP_406_NOT_ACCEPTABLE, detail="Password is not strong!")
        user.password = hash(details.new_password)
    else:
        otp.attempts += 1
        if otp.attempts >= 5:
            session.delete(otp)
            session.commit()
            raise HTTPException(status_code=status.HTTP_406_NOT_ACCEPTABLE, detail="You exceeded the max attempt. Try generating new OTP.")
        session.add(otp)
        session.commit()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid OTP. Attempts remaining: {5 - otp.attempts}",
        )

    session.add(user)
    session.delete(otp)
    session.commit()

    return {"message": "Password changed successfully"}


# OTP verification

# Generating and Sending OTP
@router.post("/forgot-password/otp", status_code = status.HTTP_200_OK)
async def request_otp(
    details: ForgotPasswordRequest,
    background_task: BackgroundTasks,
    session: SessionDep,
    _: None = Depends(rate_limit("otp_request", max_requests=5, window_seconds=300)),
):
    identifier = details.identifier.strip()
    if "@" in identifier:
        user = session.exec(select(User).where(User.email == identifier)).first()
    else:
        user = session.exec(select(User).where(User.phone == identifier)).first()

    if not user:
        return {"message": "An OTP has been sent successfully."}

    # Delete existing OTPs before creating a new one
    existing_otps = session.exec(select(OTPVerification).where(OTPVerification.user_id == user.id)).all()
    for old_otp in existing_otps:
        session.delete(old_otp)
    
    otp = create_otp()
    background_task.add_task(send_otp, otp, email=identifier)

    detail = OTPVerification(
        user_id=user.id,
        otp=hash(otp),
    )

    session.add(detail)
    session.commit()

    response_payload = {"message": "An OTP has been sent successfully."}
    if _is_demo_mode():
        response_payload["demo_otp"] = otp
    return response_payload

# Verifying User's OTP
@router.post("/forgot-password/verify")
async def read_otp(
    details: VerifyOTPRequest,
    session: SessionDep,
    _: None = Depends(rate_limit("otp_verify", max_requests=10, window_seconds=300)),
):
    identifier = details.identifier.strip()
    if "@" in identifier:
        user = session.exec(select(User).where(User.email == identifier)).first()
    else:
        user = session.exec(select(User).where(User.phone == identifier)).first()

    if not user:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid or expired OTP.")

    target = session.exec(select(OTPVerification).where(OTPVerification.user_id == user.id)).first()
    if not target:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid or expired OTP.")

    check_otp_expiry(target, session)
    
    if not verify(str(details.otp), target.otp):
        target.attempts += 1
        if target.attempts >= 5:
            session.delete(target)
            session.commit()
            raise HTTPException(status_code=status.HTTP_406_NOT_ACCEPTABLE, detail="You exceeded the max attempt. Try generating new OTP.")
        session.add(target)
        session.commit()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Wrong OTP. Try again! Attempts remaining: {5 - target.attempts}")

    if target.is_used:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="OTP has already been used. Try generating a new one")

    target.is_used = True
    session.add(target)
    session.commit()
    
    return {"message": "OTP validated successfully"}

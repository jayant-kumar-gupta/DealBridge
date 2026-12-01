import os
from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

os.environ.setdefault("DATABASE_URL", "sqlite://")
os.environ.setdefault("SECRET_KEY", "test-secret-key-for-dealbridge-pytest-suite")
os.environ.setdefault("RATE_LIMIT_ENABLED", "false")
os.environ.setdefault("AUTO_CREATE_TABLES", "false")

from app.core.database import get_session
from app.core.rate_limit import rate_limiter
from app.core.utils import create_access_token, hash as hash_password
from app.main import app
from app.models.database import Category, Partner, PartnerPrice, Product, User


@pytest.fixture()
def engine():
    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(test_engine, "connect")
    def _set_sqlite_pragma(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    SQLModel.metadata.create_all(test_engine)
    yield test_engine
    SQLModel.metadata.drop_all(test_engine)
    test_engine.dispose()


@pytest.fixture()
def session(engine) -> Generator[Session, None, None]:
    with Session(engine) as db_session:
        yield db_session


@pytest.fixture()
def client(session: Session) -> Generator[TestClient, None, None]:
    rate_limiter.clear()

    def _override_get_session():
        yield session

    app.dependency_overrides[get_session] = _override_get_session
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
    rate_limiter.clear()


@pytest.fixture()
def make_user(session: Session):
    def _create_user(
        *,
        email: str = "user@example.com",
        phone: str = "9000000001",
        password: str = "StrongPass1!",
        firstname: str = "Test",
        lastname: str = "User",
        is_admin: bool = False,
    ) -> User:
        user = User(
            email=email,
            phone=phone,
            password=hash_password(password),
            firstname=firstname,
            lastname=lastname,
            is_admin=is_admin,
        )
        session.add(user)
        session.commit()
        session.refresh(user)
        return user

    return _create_user


@pytest.fixture()
def regular_user(make_user) -> User:
    return make_user(email="alice@example.com", phone="9000000001")


@pytest.fixture()
def second_user(make_user) -> User:
    return make_user(email="bob@example.com", phone="9000000002", firstname="Bob")


@pytest.fixture()
def admin_user(make_user) -> User:
    return make_user(
        email="admin@dealbridge.com",
        phone="9999999999",
        firstname="Admin",
        lastname="User",
        is_admin=True,
    )


def auth_header_for(user: User) -> dict[str, str]:
    token = create_access_token(
        {
            "user_id": user.id,
            "user_email": user.email,
            "role": "admin" if user.is_admin else "user",
        }
    )
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture()
def user_headers(regular_user: User) -> dict[str, str]:
    return auth_header_for(regular_user)


@pytest.fixture()
def second_user_headers(second_user: User) -> dict[str, str]:
    return auth_header_for(second_user)


@pytest.fixture()
def admin_headers(admin_user: User) -> dict[str, str]:
    return auth_header_for(admin_user)


@pytest.fixture()
def seeded_catalog(session: Session) -> dict:
    category = Category(name="Electronics", slug="electronics", product_count=2)
    session.add(category)
    session.flush()

    p1 = Product(
        name="Wireless Mouse",
        slug="wireless-mouse",
        brand="LogiTech",
        category_id=category.id,
        description="Ergonomic mouse",
        short_describe="2.4GHz mouse",
        our_deal=19.99,
        marked_price=29.99,
    )
    p2 = Product(
        name="Mechanical Keyboard",
        slug="mechanical-keyboard",
        brand="KeyChron",
        category_id=category.id,
        description="Tactile keyboard",
        short_describe="RGB mechanical",
        our_deal=79.50,
        marked_price=99.50,
    )
    session.add(p1)
    session.add(p2)

    partner_fast = Partner(name="PrimeDeals", badge_color="#2ECC71", website_url="https://primedeals.example.com")
    partner_alt = Partner(name="MegaMart", badge_color="#E74C3C", website_url="https://megamart.example.com")
    session.add(partner_fast)
    session.add(partner_alt)
    session.flush()

    pp1 = PartnerPrice(
        product_id=p1.id,
        partner_id=partner_fast.id,
        partner_price=19.99,
        marked_price=29.99,
        stock_count=5,
    )
    pp1_alt = PartnerPrice(
        product_id=p1.id,
        partner_id=partner_alt.id,
        partner_price=24.99,
        marked_price=29.99,
        stock_count=10,
    )
    pp2 = PartnerPrice(
        product_id=p2.id,
        partner_id=partner_fast.id,
        partner_price=79.50,
        marked_price=99.50,
        stock_count=3,
    )
    session.add_all([pp1, pp1_alt, pp2])
    session.commit()
    session.refresh(category)
    session.refresh(p1)
    session.refresh(p2)
    session.refresh(partner_fast)
    session.refresh(partner_alt)

    return {
        "category": category,
        "products": [p1, p2],
        "partners": [partner_fast, partner_alt],
    }

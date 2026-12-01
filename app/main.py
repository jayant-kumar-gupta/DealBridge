import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.api.v1.endpoints import (
    addresses,
    carts,
    categories,
    orders,
    partner_price,
    partners,
    price_history,
    product_spec,
    product_tags,
    products,
    ratings_reviews,
    seed_database,
    tags,
    user_auth,
)
from app.core.config import settings
from app.core.database import create_db_and_tables

logger = logging.getLogger(__name__)

IMMUTABLE_ASSET_EXTENSIONS = (
    ".png",
    ".jpg",
    ".jpeg",
    ".webp",
    ".gif",
    ".svg",
    ".ico",
    ".woff",
    ".woff2",
)
REVALIDATED_ASSET_EXTENSIONS = (".css", ".js")


@asynccontextmanager
async def lifespan(app: FastAPI):
    if settings.AUTO_CREATE_TABLES:
        create_db_and_tables()
    if settings.DEMO_MODE:
        logger.warning("DealBridge running with DEMO_MODE enabled (OTP demo responses active).")
    yield


app = FastAPI(
    title=settings.PROJECT_NAME,
    version=settings.VERSION,
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins_list,
    allow_origin_regex=r"https://dealbridge.*\.onrender\.com",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Total-Count"],
)


@app.middleware("http")
async def set_cache_headers(request, call_next):
    response = await call_next(request)
    path = request.url.path.lower()
    if path.startswith("/api/"):
        response.headers.setdefault("Cache-Control", "no-store")
    elif path.endswith(IMMUTABLE_ASSET_EXTENSIONS):
        response.headers["Cache-Control"] = "public, max-age=86400"
    elif path.endswith(REVALIDATED_ASSET_EXTENSIONS):
        response.headers["Cache-Control"] = "public, max-age=3600"
    else:
        response.headers["Cache-Control"] = "no-cache"
    return response


api_prefix = settings.API_V1_STR
app.include_router(categories.router, prefix=api_prefix)
app.include_router(user_auth.router, prefix=api_prefix)
app.include_router(products.router, prefix=api_prefix)
app.include_router(partners.router, prefix=api_prefix)
app.include_router(partner_price.router, prefix=api_prefix)
app.include_router(ratings_reviews.router, prefix=api_prefix)
app.include_router(carts.router, prefix=api_prefix)
app.include_router(orders.router, prefix=api_prefix)
app.include_router(addresses.router, prefix=api_prefix)
app.include_router(product_spec.router, prefix=api_prefix)
app.include_router(tags.router, prefix=api_prefix)
app.include_router(product_tags.router, prefix=api_prefix)
app.include_router(price_history.router, prefix=api_prefix)
app.include_router(seed_database.router, prefix=api_prefix)


@app.get("/health", tags=["Health"])
def health_check():
    """Health check endpoint to verify backend status."""
    return {"status": "healthy", "service": settings.PROJECT_NAME, "version": settings.VERSION}


app.mount(
    "/",
    StaticFiles(directory="frontend", html=True),
    name="static",
)

"""
╔══════════════════════════════════════════════════════════════════════════════╗
║         MECCO — Warehouse Management System (WMS)                          ║
║         main.py — FastAPI Application Entry Point                          ║
║                                                                              ║
║         Prepared by: Ismail Makame Ali                                      ║
║         Organization: Mwananchi Engineering & Contracting Company Ltd       ║
║         Ref: MECCO-WMS-001 | Date: 13 March 2026                           ║
╚══════════════════════════════════════════════════════════════════════════════╝

Run the server:
  uvicorn main:app --reload --host 0.0.0.0 --port 8000

Interactive API docs:
  http://localhost:8000/docs      ← Swagger UI
  http://localhost:8000/redoc     ← ReDoc

Project structure:
  main.py                   ← You are here
  database.py               ← Engine, session, Base, get_db
  models.py                 ← SQLAlchemy ORM table definitions
  schemas.py                ← Pydantic request / response schemas
  crud.py                   ← All DB operations
  routers/
    __init__.py             ← Empty package marker
    auth.py                 ← POST /auth/login, /auth/logout
    users.py                ← CRUD /users
    warehouses.py           ← CRUD /warehouses
    suppliers.py            ← CRUD /suppliers
    items.py                ← CRUD /items + barcode scan + label
    employees.py            ← CRUD /employees + status + history
    stock_transactions.py   ← /transactions/stock-in|out|transfer|adjust
    alerts.py               ← GET/PATCH /alerts
    audit_logs.py           ← GET /audit-logs (Admin only)
"""

# ──────────────────────────────────────────────────────────────────────────────
# IMPORTS
# ──────────────────────────────────────────────────────────────────────────────
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

import models          # noqa: F401 — must import before init_db so all ORM
                       # models are registered with SQLAlchemy metadata
from database import init_db

from routers import (
    auth,
    users,
    warehouses,
    suppliers,
    items,
    employees,
    stock_transactions,
    alerts,
    audit_logs,
    alert_settings,
)


# ──────────────────────────────────────────────────────────────────────────────
# LIFESPAN — runs on startup and shutdown
# ──────────────────────────────────────────────────────────────────────────────
@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Startup: create all database tables if they do not exist.
    In production replace init_db() with Alembic migrations:
        alembic upgrade head
    """
    init_db()
    print("✅  MECCO WMS is running.")
    yield
    # shutdown code here (close external connections, flush caches, etc.)
    print("⛔  MECCO WMS shutting down.")


# ──────────────────────────────────────────────────────────────────────────────
# APPLICATION INSTANCE
# ──────────────────────────────────────────────────────────────────────────────
app = FastAPI(
    title       = "MECCO Warehouse Management System",
    description = (
        "REST API for the Mwananchi Engineering & Contracting Company (MECCO) "
        "Warehouse Management System. Manages inventory, stock movements, "
        "employees, alerts, and reports across multiple warehouse locations."
    ),
    version     = "1.0.0",
    contact     = {
        "name":  "Ismail Makame Ali",
        "email": "info@mecco.co.tz",
    },
    license_info = {
        "name": "Proprietary — MECCO Internal Use Only",
    },
    lifespan    = lifespan,
    docs_url    = "/docs",
    redoc_url   = "/redoc",
)


# ──────────────────────────────────────────────────────────────────────────────
# CORS  (adjust origins for production)
# ──────────────────────────────────────────────────────────────────────────────
app.add_middleware(
    CORSMiddleware,
    allow_origins     = ["*"],    # ← Lock this down in production
    allow_credentials = True,
    allow_methods     = ["*"],
    allow_headers     = ["*"],
)


# ──────────────────────────────────────────────────────────────────────────────
# ROUTERS
# ──────────────────────────────────────────────────────────────────────────────
app.include_router(auth.router,              prefix="/auth",              tags=["Authentication"])
app.include_router(users.router,             prefix="/users",             tags=["Users"])
app.include_router(warehouses.router,        prefix="/warehouses",        tags=["Warehouses"])
app.include_router(suppliers.router,         prefix="/suppliers",         tags=["Suppliers"])
app.include_router(items.router,             prefix="/items",             tags=["Items"])
app.include_router(employees.router,         prefix="/employees",         tags=["Employees"])
app.include_router(stock_transactions.router,prefix="/transactions",      tags=["Stock Transactions"])
app.include_router(alerts.router,            prefix="/alerts",            tags=["Alerts"])
app.include_router(audit_logs.router,        prefix="/audit-logs",        tags=["Audit Logs"])
app.include_router(alert_settings.router,   prefix="/alert-settings",    tags=["Alert Settings"])


# ──────────────────────────────────────────────────────────────────────────────
# ROOT HEALTH CHECK
# ──────────────────────────────────────────────────────────────────────────────
@app.get("/", tags=["Health"], summary="Health check")
def root():
    """
    Returns a simple alive message. Used by load balancers and monitoring tools.
    """
    return {
        "system":  "MECCO Warehouse Management System",
        "version": "1.0.0",
        "status":  "running",
        "docs":    "/docs",
    }


@app.get("/health", tags=["Health"], summary="Detailed health check")
def health():
    return JSONResponse(content={"status": "ok", "database": "connected"})
# routers/__init__.py
# MECCO WMS — Router package marker.
# Import all router modules here so main.py can use a single import.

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
)

from . import alert_settings

__all__ = [
    "auth",
    "users",
    "warehouses",
    "suppliers",
    "items",
    "employees",
    "stock_transactions",
    "alerts",
    "audit_logs",
    "alert_settings",
]
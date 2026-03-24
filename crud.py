"""
╔══════════════════════════════════════════════════════════════════════════════╗
║         MECCO — Warehouse Management System (WMS)                          ║
║         crud.py — Create / Read / Update / Delete Operations               ║
║                                                                              ║
║         Prepared by: Ismail Makame Ali                                      ║
║         Organization: Mwananchi Engineering & Contracting Company Ltd       ║
║         Ref: MECCO-WMS-001 | Date: 13 March 2026                           ║
╚══════════════════════════════════════════════════════════════════════════════╝

Every database operation for the MECCO WMS lives here.
Routers call these functions — they never touch the DB directly.

CRUD modules:
  ─ CRUDUser          : create, get, list, update, deactivate, authenticate
  ─ CRUDWarehouse     : create, get, list, update, deactivate
  ─ CRUDSupplier      : create, get, list, update, deactivate
  ─ CRUDItem          : create, get, get_by_barcode, list, update, deactivate
  ─ CRUDEmployee      : create, get, get_by_employee_no, list, update,
                        change_status, get_item_history
  ─ CRUDTransaction   : stock_in, stock_out, transfer, adjustment,
                        get, list, get_ledger, get_item_movement
  ─ CRUDAlert         : get, list_active, update_status, auto_check_and_raise
  ─ CRUDAuditLog      : log, get, list
  ─ CRUDDashboard     : get_summary
  ─ CRUDReport        : daily, monthly_usage, low_stock, supplier, item_movement

Design rules:
  • All functions accept a SQLAlchemy Session as their first argument.
  • Commit / rollback is the responsibility of the CALLER (router / service).
    Functions only add objects to the session and flush — never commit.
    Exception: stock operations flush inside a single transaction block.
  • Passwords are hashed via passlib — never stored plain-text.
  • Audit log entries are written automatically inside every mutating operation.
  • Alert checks run automatically after every stock_out and stock_in.
"""

# ──────────────────────────────────────────────────────────────────────────────
# IMPORTS
# ──────────────────────────────────────────────────────────────────────────────
from __future__ import annotations

from datetime import datetime, date, timedelta
from typing import List, Optional

from passlib.context import CryptContext
from sqlalchemy import func, and_, or_, desc
from sqlalchemy.orm import Session
import os
import smtplib
import ssl
from email.message import EmailMessage

from models import (
    User, Warehouse, Supplier, Item, Employee,
    StockTransaction, Alert, AuditLog,
    UserRole, TransactionType, AlertType, AlertStatus, AuditAction,
    EmploymentStatus, ItemCategory,
)
from models import EmailAlertSetting
from settings import settings
from schemas import (
    UserCreate, UserUpdate,
    WarehouseCreate, WarehouseUpdate,
    SupplierCreate, SupplierUpdate,
    ItemCreate, ItemUpdate,
    EmployeeCreate, EmployeeUpdate,
    StockInCreate, StockOutCreate, TransferCreate, AdjustmentCreate,
    AlertUpdateStatus,
    InventoryLedgerRow,
    DailyStockReportRow, MonthlyUsageReportRow, LowStockReportRow,
    SupplierReportRow, ItemMovementReportRow,
    StockByCategory, StockByWarehouse, TopUsedItem, DashboardSummary,
)

# ──────────────────────────────────────────────────────────────────────────────
# PASSWORD HASHING
# ──────────────────────────────────────────────────────────────────────────────
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


def hash_password(plain: str) -> str:
    return pwd_context.hash(plain)


def verify_password(plain: str, hashed: str) -> bool:
    return pwd_context.verify(plain, hashed)


# ──────────────────────────────────────────────────────────────────────────────
# INTERNAL HELPER — write an audit log entry
# ──────────────────────────────────────────────────────────────────────────────
def _audit(
    db: Session,
    action: AuditAction,
    resource_type: str,
    description: str,
    user_id: Optional[str] = None,
    resource_id: Optional[str] = None,
    ip_address: Optional[str] = None,
) -> AuditLog:
    """
    Add an audit log entry to the session.
    Called internally by every mutating CRUD function.
    """
    entry = AuditLog(
        action        = action,
        resource_type = resource_type,
        description   = description,
        user_id       = user_id,
        resource_id   = resource_id,
        ip_address    = ip_address,
    )
    db.add(entry)
    return entry


# Optional helper: send alert emails to Admin and Manager users
def _send_alert_email(db: Session, alert: Alert) -> None:
    """
    Attempt to send an email notification for a newly created Alert.

    Uses environment variables for SMTP configuration. If not configured
    or if sending fails, this function will write an audit log and return
    without raising so as not to block the main DB transaction flow.

    Environment variables used:
      SEND_ALERT_EMAILS  = '1' or 'true' to enable sending (optional)
      SMTP_HOST          = smtp.example.com
      SMTP_PORT          = 587
      SMTP_USER          = username (optional)
      SMTP_PASS          = password (optional)
      ALERTS_FROM_EMAIL  = sender@example.com
    """
    # Use central settings
    if not settings.SEND_ALERT_EMAILS:
        return

    smtp_host = settings.SMTP_HOST
    smtp_port = settings.SMTP_PORT
    smtp_user = settings.SMTP_USER
    smtp_pass = settings.SMTP_PASS
    from_email = settings.ALERTS_FROM_EMAIL or smtp_user

    if not smtp_host or not from_email:
        _audit(
            db, AuditAction.CREATE, "AlertEmail",
            f"Alert email not sent: SMTP_HOST or ALERTS_FROM_EMAIL not configured.",
            user_id=None, resource_id=alert.id,
        )
        return

    # Determine recipients using EmailAlertSetting rules (warehouse, category)
    recipients_set = set()
    try:
        item = db.query(Item).filter(Item.id == alert.item_id).first()
    except Exception:
        item = None

    try:
        q = db.query(EmailAlertSetting).filter(EmailAlertSetting.enabled == True)
        # match warehouse and/or category if present
        candidates = q.all()
        for s in candidates:
            match = False
            if s.warehouse_id and item and s.warehouse_id == item.warehouse_id:
                match = True
            if s.category and item and s.category == item.category:
                match = True
            # global setting (no warehouse and no category) applies to all
            if not s.warehouse_id and not s.category:
                match = True
            if match and s.recipients:
                for r in [e.strip() for e in s.recipients.split(",") if e.strip()]:
                    recipients_set.add(r)
    except Exception:
        recipients_set = set()

    # Fallback: if no configured recipients, notify active Admin/Manager users
    if not recipients_set:
        try:
            users = db.query(User).filter(
                User.role.in_([UserRole.ADMIN, UserRole.MANAGER]),
                User.is_active == True,
            ).all()
            for u in users:
                if u.email:
                    recipients_set.add(u.email)
        except Exception:
            recipients_set = set()

    if not recipients_set:
        _audit(
            db, AuditAction.CREATE, "AlertEmail",
            f"No recipients found for alert {alert.id}.",
            user_id=None, resource_id=alert.id,
        )
        return

    recipients = list(recipients_set)

    item_name = item.item_name if item else alert.item_id
    subject = f"MECCO WMS Alert: {alert.alert_type.value.replace('_',' ').title()} — {item_name}"
    body = (
        f"{alert.message}\n\n"
        f"Current quantity: {alert.current_qty}\n"
        f"Threshold: {alert.threshold}\n"
        f"Item ID: {alert.item_id}\n"
        f"Alert ID: {alert.id}\n"
    )

    msg = EmailMessage()
    msg["From"] = from_email
    msg["To"] = ", ".join(recipients)
    msg["Subject"] = subject
    msg.set_content(body)

    try:
        context = ssl.create_default_context()
        with smtplib.SMTP(smtp_host, smtp_port, timeout=10) as server:
            server.starttls(context=context)
            if smtp_user and smtp_pass:
                server.login(smtp_user, smtp_pass)
            server.send_message(msg)
        _audit(
            db, AuditAction.CREATE, "AlertEmail",
            f"Alert email sent to {len(recipients)} recipients for alert {alert.id}.",
            user_id=None, resource_id=alert.id,
        )
    except Exception as e:
        # Do not raise — just write an audit entry so the failure is visible.
        _audit(
            db, AuditAction.CREATE, "AlertEmail",
            f"Failed to send alert email for alert {alert.id}: {e}",
            user_id=None, resource_id=alert.id,
        )


# ══════════════════════════════════════════════════════════════════════════════
# ███  USER CRUD
# ══════════════════════════════════════════════════════════════════════════════

class CRUDUser:
    """
    Manage WMS system users (Admin, Store Keeper, Manager).
    Technicians / field staff are in CRUDEmployee — not here.
    """

    @staticmethod
    def create(db: Session, payload: UserCreate, actor_id: Optional[str] = None) -> User:
        """Create a new system user. Hashes the password before saving."""
        user = User(
            full_name       = payload.full_name,
            username        = payload.username.lower().strip(),
            email           = payload.email.lower().strip(),
            hashed_password = hash_password(payload.password),
            role            = payload.role,
            is_active       = True,
        )
        db.add(user)
        db.flush()   # flush to get user.id before audit
        _audit(
            db, AuditAction.CREATE, "User",
            f"Created user '{user.username}' with role {user.role}",
            user_id=actor_id, resource_id=user.id,
        )
        return user

    @staticmethod
    def get(db: Session, user_id: str) -> Optional[User]:
        """Fetch a single user by primary key."""
        return db.query(User).filter(User.id == user_id).first()

    @staticmethod
    def get_by_username(db: Session, username: str) -> Optional[User]:
        return db.query(User).filter(
            func.lower(User.username) == username.lower().strip()
        ).first()

    @staticmethod
    def get_by_email(db: Session, email: str) -> Optional[User]:
        return db.query(User).filter(
            func.lower(User.email) == email.lower().strip()
        ).first()

    @staticmethod
    def list(
        db: Session,
        role: Optional[UserRole] = None,
        is_active: Optional[bool] = None,
        skip: int = 0,
        limit: int = 100,
    ) -> List[User]:
        """List users with optional filters."""
        q = db.query(User)
        if role      is not None: q = q.filter(User.role      == role)
        if is_active is not None: q = q.filter(User.is_active == is_active)
        return q.order_by(User.full_name).offset(skip).limit(limit).all()

    @staticmethod
    def update(
        db: Session,
        user_id: str,
        payload: UserUpdate,
        actor_id: Optional[str] = None,
    ) -> Optional[User]:
        """Partial update — only fields supplied in the payload are changed."""
        user = db.query(User).filter(User.id == user_id).first()
        if not user:
            return None
        data = payload.model_dump(exclude_unset=True)
        for field, value in data.items():
            setattr(user, field, value)
        _audit(
            db, AuditAction.UPDATE, "User",
            f"Updated user '{user.username}': {list(data.keys())}",
            user_id=actor_id, resource_id=user_id,
        )
        return user

    @staticmethod
    def deactivate(db: Session, user_id: str, actor_id: Optional[str] = None) -> Optional[User]:
        """Soft-delete: set is_active=False rather than physically removing."""
        user = db.query(User).filter(User.id == user_id).first()
        if not user:
            return None
        user.is_active = False
        _audit(
            db, AuditAction.UPDATE, "User",
            f"Deactivated user '{user.username}'",
            user_id=actor_id, resource_id=user_id,
        )
        return user

    @staticmethod
    def authenticate(db: Session, username: str, password: str) -> Optional[User]:
        """
        Verify credentials. Returns the User on success, None on failure.
        Updates last_login_at on successful authentication.
        """
        user = CRUDUser.get_by_username(db, username)
        if not user or not user.is_active:
            return None
        if not verify_password(password, user.hashed_password):
            return None
        user.last_login_at = datetime.utcnow()
        _audit(
            db, AuditAction.LOGIN, "User",
            f"User '{user.username}' logged in",
            user_id=user.id,
        )
        return user

    @staticmethod
    def change_password(
        db: Session,
        user_id: str,
        new_password: str,
        actor_id: Optional[str] = None,
    ) -> Optional[User]:
        user = db.query(User).filter(User.id == user_id).first()
        if not user:
            return None
        user.hashed_password = hash_password(new_password)
        _audit(
            db, AuditAction.UPDATE, "User",
            f"Password changed for user '{user.username}'",
            user_id=actor_id, resource_id=user_id,
        )
        return user


# ══════════════════════════════════════════════════════════════════════════════
# ███  WAREHOUSE CRUD
# ══════════════════════════════════════════════════════════════════════════════

class CRUDWarehouse:

    @staticmethod
    def create(db: Session, payload: WarehouseCreate, actor_id: Optional[str] = None) -> Warehouse:
        wh = Warehouse(**payload.model_dump())
        db.add(wh)
        db.flush()
        _audit(
            db, AuditAction.CREATE, "Warehouse",
            f"Created warehouse '{wh.name}'",
            user_id=actor_id, resource_id=wh.id,
        )
        return wh

    @staticmethod
    def get(db: Session, warehouse_id: str) -> Optional[Warehouse]:
        return db.query(Warehouse).filter(Warehouse.id == warehouse_id).first()

    @staticmethod
    def get_by_name(db: Session, name: str) -> Optional[Warehouse]:
        return db.query(Warehouse).filter(
            func.lower(Warehouse.name) == name.lower().strip()
        ).first()

    @staticmethod
    def list(
        db: Session,
        is_active: Optional[bool] = True,
        skip: int = 0,
        limit: int = 100,
    ) -> List[Warehouse]:
        q = db.query(Warehouse)
        if is_active is not None:
            q = q.filter(Warehouse.is_active == is_active)
        return q.order_by(Warehouse.name).offset(skip).limit(limit).all()

    @staticmethod
    def update(
        db: Session,
        warehouse_id: str,
        payload: WarehouseUpdate,
        actor_id: Optional[str] = None,
    ) -> Optional[Warehouse]:
        wh = db.query(Warehouse).filter(Warehouse.id == warehouse_id).first()
        if not wh:
            return None
        data = payload.model_dump(exclude_unset=True)
        for field, value in data.items():
            setattr(wh, field, value)
        _audit(
            db, AuditAction.UPDATE, "Warehouse",
            f"Updated warehouse '{wh.name}': {list(data.keys())}",
            user_id=actor_id, resource_id=warehouse_id,
        )
        return wh

    @staticmethod
    def deactivate(db: Session, warehouse_id: str, actor_id: Optional[str] = None) -> Optional[Warehouse]:
        wh = db.query(Warehouse).filter(Warehouse.id == warehouse_id).first()
        if not wh:
            return None
        wh.is_active = False
        _audit(
            db, AuditAction.UPDATE, "Warehouse",
            f"Deactivated warehouse '{wh.name}'",
            user_id=actor_id, resource_id=warehouse_id,
        )
        return wh


# ══════════════════════════════════════════════════════════════════════════════
# ███  SUPPLIER CRUD
# ══════════════════════════════════════════════════════════════════════════════

class CRUDSupplier:

    @staticmethod
    def create(db: Session, payload: SupplierCreate, actor_id: Optional[str] = None) -> Supplier:
        supplier = Supplier(**payload.model_dump())
        db.add(supplier)
        db.flush()
        _audit(
            db, AuditAction.CREATE, "Supplier",
            f"Created supplier '{supplier.name}'",
            user_id=actor_id, resource_id=supplier.id,
        )
        return supplier

    @staticmethod
    def get(db: Session, supplier_id: str) -> Optional[Supplier]:
        return db.query(Supplier).filter(Supplier.id == supplier_id).first()

    @staticmethod
    def get_by_name(db: Session, name: str) -> Optional[Supplier]:
        return db.query(Supplier).filter(
            func.lower(Supplier.name) == name.lower().strip()
        ).first()

    @staticmethod
    def list(
        db: Session,
        is_active: Optional[bool] = True,
        skip: int = 0,
        limit: int = 100,
    ) -> List[Supplier]:
        q = db.query(Supplier)
        if is_active is not None:
            q = q.filter(Supplier.is_active == is_active)
        return q.order_by(Supplier.name).offset(skip).limit(limit).all()

    @staticmethod
    def update(
        db: Session,
        supplier_id: str,
        payload: SupplierUpdate,
        actor_id: Optional[str] = None,
    ) -> Optional[Supplier]:
        supplier = db.query(Supplier).filter(Supplier.id == supplier_id).first()
        if not supplier:
            return None
        data = payload.model_dump(exclude_unset=True)
        for field, value in data.items():
            setattr(supplier, field, value)
        _audit(
            db, AuditAction.UPDATE, "Supplier",
            f"Updated supplier '{supplier.name}': {list(data.keys())}",
            user_id=actor_id, resource_id=supplier_id,
        )
        return supplier

    @staticmethod
    def deactivate(db: Session, supplier_id: str, actor_id: Optional[str] = None) -> Optional[Supplier]:
        supplier = db.query(Supplier).filter(Supplier.id == supplier_id).first()
        if not supplier:
            return None
        supplier.is_active = False
        _audit(
            db, AuditAction.UPDATE, "Supplier",
            f"Deactivated supplier '{supplier.name}'",
            user_id=actor_id, resource_id=supplier_id,
        )
        return supplier


# ══════════════════════════════════════════════════════════════════════════════
# ███  ITEM CRUD
# ══════════════════════════════════════════════════════════════════════════════

class CRUDItem:

    @staticmethod
    def create(db: Session, payload: ItemCreate, actor_id: Optional[str] = None) -> Item:
        """
        Create a new inventory item. item_code is auto-generated by the
        SQLAlchemy before_insert event in models.py if left blank.
        """
        data = payload.model_dump()
        item = Item(**data)
        db.add(item)
        db.flush()
        # If no barcode was provided, default it to the generated item_code.
        # item_code is generated on INSERT via the SQLAlchemy before_insert
        # event, which runs at flush(). After flush, item.item_code is set.
        if not item.barcode:
            # Use the item_code as the barcode value to ensure a default
            # barcode exists and remains unique (item_code is unique).
            item.barcode = item.item_code
            db.flush()
        _audit(
            db, AuditAction.CREATE, "Item",
            f"Created item '{item.item_name}' [{item.item_code}] in warehouse {item.warehouse_id}",
            user_id=actor_id, resource_id=item.id,
        )
        return item

    @staticmethod
    def get(db: Session, item_id: str) -> Optional[Item]:
        return db.query(Item).filter(Item.id == item_id).first()

    @staticmethod
    def get_by_code(db: Session, item_code: str) -> Optional[Item]:
        return db.query(Item).filter(Item.item_code == item_code.upper()).first()

    @staticmethod
    def get_by_barcode(db: Session, barcode: str) -> Optional[Item]:
        """
        Used when scanning a physical barcode label. Returns the item and its
        last-issued employee via the transactions relationship.
        """
        return db.query(Item).filter(Item.barcode == barcode).first()

    @staticmethod
    def list(
        db: Session,
        warehouse_id: Optional[str] = None,
        category: Optional[ItemCategory] = None,
        is_active: Optional[bool] = True,
        low_stock_only: bool = False,
        search: Optional[str] = None,
        skip: int = 0,
        limit: int = 100,
    ) -> List[Item]:
        """
        Flexible item listing with optional filters:
          warehouse_id   → filter by warehouse
          category       → filter by item category
          is_active      → True = active items only (default)
          low_stock_only → True = items below minimum_stock_level
          search         → partial match on item_name or item_code
        """
        q = db.query(Item)
        if warehouse_id   is not None: q = q.filter(Item.warehouse_id == warehouse_id)
        if category       is not None: q = q.filter(Item.category     == category)
        if is_active      is not None: q = q.filter(Item.is_active    == is_active)
        if low_stock_only:
            q = q.filter(Item.quantity <= Item.minimum_stock_level)
        if search:
            pattern = f"%{search.lower()}%"
            q = q.filter(
                or_(
                    func.lower(Item.item_name).like(pattern),
                    func.lower(Item.item_code).like(pattern),
                )
            )
        return q.order_by(Item.item_name).offset(skip).limit(limit).all()

    @staticmethod
    def update(
        db: Session,
        item_id: str,
        payload: ItemUpdate,
        actor_id: Optional[str] = None,
    ) -> Optional[Item]:
        item = db.query(Item).filter(Item.id == item_id).first()
        if not item:
            return None
        data = payload.model_dump(exclude_unset=True)
        for field, value in data.items():
            setattr(item, field, value)
        _audit(
            db, AuditAction.UPDATE, "Item",
            f"Updated item '{item.item_name}' [{item.item_code}]: {list(data.keys())}",
            user_id=actor_id, resource_id=item_id,
        )
        return item

    @staticmethod
    def deactivate(db: Session, item_id: str, actor_id: Optional[str] = None) -> Optional[Item]:
        item = db.query(Item).filter(Item.id == item_id).first()
        if not item:
            return None
        item.is_active = False
        _audit(
            db, AuditAction.DELETE, "Item",
            f"Deactivated item '{item.item_name}' [{item.item_code}]",
            user_id=actor_id, resource_id=item_id,
        )
        return item

    @staticmethod
    def get_last_issued_employee(db: Session, item_id: str) -> Optional[Employee]:
        """
        Returns the employee who most recently received this item.
        Used when scanning a barcode to answer "who has this item?".
        """
        tx = (
            db.query(StockTransaction)
            .filter(
                StockTransaction.item_id         == item_id,
                StockTransaction.transaction_type == TransactionType.STOCK_OUT,
                StockTransaction.employee_id      != None,          # noqa: E711
            )
            .order_by(desc(StockTransaction.transaction_date))
            .first()
        )
        if tx and tx.employee_id:
            return db.query(Employee).filter(Employee.id == tx.employee_id).first()
        return None


# ══════════════════════════════════════════════════════════════════════════════
# ███  EMPLOYEE CRUD
# ══════════════════════════════════════════════════════════════════════════════

class CRUDEmployee:
    """
    MECCO technicians and field staff.
    They have no WMS login — they are linked to StockTransactions by employee_id.
    """

    @staticmethod
    def create(db: Session, payload: EmployeeCreate, actor_id: Optional[str] = None) -> Employee:
        """
        Register a new employee / technician.
        employee_no is auto-generated by models.py event if left blank.
        """
        data = payload.model_dump()
        employee = Employee(**data)
        db.add(employee)
        db.flush()
        _audit(
            db, AuditAction.CREATE, "Employee",
            f"Registered employee '{employee.full_name}' [{employee.employee_no}] "
            f"— {employee.department or 'No department'} / {employee.job_title or 'No title'}",
            user_id=actor_id, resource_id=employee.id,
        )
        return employee

    @staticmethod
    def get(db: Session, employee_id: str) -> Optional[Employee]:
        return db.query(Employee).filter(Employee.id == employee_id).first()

    @staticmethod
    def get_by_employee_no(db: Session, employee_no: str) -> Optional[Employee]:
        return db.query(Employee).filter(
            Employee.employee_no == employee_no.upper().strip()
        ).first()

    @staticmethod
    def get_by_national_id(db: Session, national_id: str) -> Optional[Employee]:
        return db.query(Employee).filter(Employee.national_id == national_id.strip()).first()

    @staticmethod
    def get_by_zanzibar_id(db: Session, zanzibar_id: str) -> Optional[Employee]:
        return db.query(Employee).filter(Employee.zanzibar_id == zanzibar_id.strip()).first()

    @staticmethod
    def list(
        db: Session,
        department: Optional[str] = None,
        employment_status: Optional[EmploymentStatus] = None,
        search: Optional[str] = None,
        skip: int = 0,
        limit: int = 100,
    ) -> List[Employee]:
        """
        List employees. For the Stock Out dropdown, call with:
            employment_status=EmploymentStatus.ACTIVE
        to only show employees who can receive items.
        """
        q = db.query(Employee)
        if department:
            q = q.filter(func.lower(Employee.department) == department.lower())
        if employment_status is not None:
            q = q.filter(Employee.employment_status == employment_status)
        if search:
            pattern = f"%{search.lower()}%"
            q = q.filter(
                or_(
                    func.lower(Employee.full_name).like(pattern),
                    func.lower(Employee.employee_no).like(pattern),
                    func.lower(Employee.department).like(pattern),
                )
            )
        return q.order_by(Employee.full_name).offset(skip).limit(limit).all()

    @staticmethod
    def update(
        db: Session,
        employee_id: str,
        payload: EmployeeUpdate,
        actor_id: Optional[str] = None,
    ) -> Optional[Employee]:
        employee = db.query(Employee).filter(Employee.id == employee_id).first()
        if not employee:
            return None
        data = payload.model_dump(exclude_unset=True)
        for field, value in data.items():
            setattr(employee, field, value)
        _audit(
            db, AuditAction.UPDATE, "Employee",
            f"Updated employee '{employee.full_name}' [{employee.employee_no}]: {list(data.keys())}",
            user_id=actor_id, resource_id=employee_id,
        )
        return employee

    @staticmethod
    def change_status(
        db: Session,
        employee_id: str,
        new_status: EmploymentStatus,
        date_left: Optional[date] = None,
        actor_id: Optional[str] = None,
    ) -> Optional[Employee]:
        """
        Change employment status — e.g. suspend, terminate, reinstate.
        Automatically sets date_left when status is TERMINATED.
        """
        employee = db.query(Employee).filter(Employee.id == employee_id).first()
        if not employee:
            return None
        old_status = employee.employment_status
        employee.employment_status = new_status
        if new_status == EmploymentStatus.TERMINATED:
            employee.date_left = date_left or date.today()
        _audit(
            db, AuditAction.UPDATE, "Employee",
            f"Employment status changed for '{employee.full_name}' [{employee.employee_no}]: "
            f"{old_status} → {new_status}",
            user_id=actor_id, resource_id=employee_id,
        )
        return employee

    @staticmethod
    def get_item_history(
        db: Session,
        employee_id: str,
        skip: int = 0,
        limit: int = 100,
    ) -> List[StockTransaction]:
        """
        All stock-out transactions for a specific employee.
        Used to answer: "What items has Ali taken from the warehouse?"
        Also used when scanning a barcode to see the full issuance history.
        """
        return (
            db.query(StockTransaction)
            .filter(
                StockTransaction.employee_id      == employee_id,
                StockTransaction.transaction_type == TransactionType.STOCK_OUT,
            )
            .order_by(desc(StockTransaction.transaction_date))
            .offset(skip)
            .limit(limit)
            .all()
        )

    @staticmethod
    def can_receive_items(employee: Employee) -> bool:
        """
        Business rule: only ACTIVE employees can receive stock-out items.
        ON_LEAVE employees are blocked for safety — supervisor override handled
        at the router level.
        """
        return employee.employment_status == EmploymentStatus.ACTIVE


# ══════════════════════════════════════════════════════════════════════════════
# ███  STOCK TRANSACTION CRUD
# ══════════════════════════════════════════════════════════════════════════════

class CRUDTransaction:
    """
    All inventory movement operations.
    Each method creates a StockTransaction, updates Item.quantity,
    writes an audit log entry, and checks for low-stock alerts.
    """

    # ── internal: update item quantity ───────────────────────────────────────
    @staticmethod
    def _update_quantity(item: Item, delta: int) -> int:
        """
        Apply a signed quantity delta to an item and return the new balance.
        Raises ValueError if the result would go below zero.
        """
        new_qty = item.quantity + delta
        if new_qty < 0:
            raise ValueError(
                f"Insufficient stock for '{item.item_name}' [{item.item_code}]. "
                f"Available: {item.quantity}, requested: {abs(delta)}."
            )
        item.quantity = new_qty
        return new_qty

    # ── internal: check and raise alerts ─────────────────────────────────────
    @staticmethod
    def _check_alerts(db: Session, item: Item) -> None:
        """
        After any quantity change, check thresholds and raise alerts if needed.
        Resolves existing alerts automatically when stock is replenished.
        """
        # ── resolve existing active alerts if stock is back above threshold ──
        existing = (
            db.query(Alert)
            .filter(
                Alert.item_id == item.id,
                Alert.status  == AlertStatus.ACTIVE,
            )
            .all()
        )
        if item.quantity > item.minimum_stock_level:
            for alert in existing:
                alert.status      = AlertStatus.RESOLVED
                alert.resolved_at = datetime.utcnow()
            return

        # ── determine alert type ──────────────────────────────────────────────
        alert_type = (
            AlertType.OUT_OF_STOCK if item.quantity == 0
            else AlertType.LOW_STOCK
        )

        # ── avoid duplicate active alerts of the same type ───────────────────
        already_active = any(a.alert_type == alert_type for a in existing)
        if already_active:
            return

        message = (
            f"'{item.item_name}' [{item.item_code}] is out of stock — please reorder."
            if alert_type == AlertType.OUT_OF_STOCK
            else (
                f"'{item.item_name}' [{item.item_code}] stock is below "
                f"{item.minimum_stock_level} {item.unit} — please reorder. "
                f"Current: {item.quantity}."
            )
        )
        db.add(Alert(
            alert_type  = alert_type,
            item_id     = item.id,
            message     = message,
            threshold   = item.minimum_stock_level,
            current_qty = item.quantity,
            status      = AlertStatus.ACTIVE,
        ))
        # Flush to get the alert.id and then attempt to send notification emails
        db.flush()
        # Find the most recent alert row for this item with ACTIVE status
        try:
            new_alert = (
                db.query(Alert)
                .filter(Alert.item_id == item.id, Alert.status == AlertStatus.ACTIVE)
                .order_by(desc(Alert.created_at))
                .first()
            )
            if new_alert:
                _send_alert_email(db, new_alert)
        except Exception:
            # Never raise from the alert-notify path; just record an audit entry
            _audit(
                db, AuditAction.CREATE, "AlertEmail",
                f"Failed to schedule/send alert email for item {item.id}.",
                user_id=None, resource_id=item.id,
            )

    # ── STOCK IN ──────────────────────────────────────────────────────────────
    @staticmethod
    def stock_in(
        db: Session,
        payload: StockInCreate,
        processed_by_id: str,
    ) -> StockTransaction:
        """
        Receive items from a supplier.
        Adds quantity to item, records transaction, checks alerts.
        Raises ValueError if the item or warehouse does not exist.
        """
        item = db.query(Item).filter(Item.id == payload.item_id).first()
        if not item:
            raise ValueError(f"Item {payload.item_id} not found.")

        wh = db.query(Warehouse).filter(Warehouse.id == payload.warehouse_id).first()
        if not wh:
            raise ValueError(f"Warehouse {payload.warehouse_id} not found.")

        new_balance = CRUDTransaction._update_quantity(item, +payload.quantity)

        tx = StockTransaction(
            transaction_type         = TransactionType.STOCK_IN,
            transaction_date         = payload.transaction_date,
            reference_number         = payload.reference_number,
            item_id                  = item.id,
            quantity                 = payload.quantity,
            balance_after            = new_balance,
            warehouse_id             = payload.warehouse_id,
            supplier_id              = payload.supplier_id,
            invoice_or_delivery_note = payload.invoice_or_delivery_note,
            notes                    = payload.notes,
            processed_by_id          = processed_by_id,
        )
        db.add(tx)
        db.flush()

        CRUDTransaction._check_alerts(db, item)

        _audit(
            db, AuditAction.CREATE, "StockTransaction",
            f"Stock In: received {payload.quantity} × '{item.item_name}' "
            f"[{item.item_code}] → warehouse '{wh.name}'. "
            f"New balance: {new_balance}.",
            user_id=processed_by_id, resource_id=tx.id,
        )
        return tx

    # ── STOCK OUT ─────────────────────────────────────────────────────────────
    @staticmethod
    def stock_out(
        db: Session,
        payload: StockOutCreate,
        processed_by_id: str,
    ) -> StockTransaction:
        """
        Issue items to an employee for a project.
        Deducts quantity from item, records transaction, checks alerts.
        Raises ValueError if employee is not ACTIVE or stock is insufficient.
        """
        item = db.query(Item).filter(Item.id == payload.item_id).first()
        if not item:
            raise ValueError(f"Item {payload.item_id} not found.")

        wh = db.query(Warehouse).filter(Warehouse.id == payload.warehouse_id).first()
        if not wh:
            raise ValueError(f"Warehouse {payload.warehouse_id} not found.")

        employee = db.query(Employee).filter(Employee.id == payload.employee_id).first()
        if not employee:
            raise ValueError(f"Employee {payload.employee_id} not found.")
        if not CRUDEmployee.can_receive_items(employee):
            raise ValueError(
                f"Employee '{employee.full_name}' [{employee.employee_no}] "
                f"cannot receive items — status is {employee.employment_status}."
            )

        new_balance = CRUDTransaction._update_quantity(item, -payload.quantity)

        tx = StockTransaction(
            transaction_type  = TransactionType.STOCK_OUT,
            transaction_date  = payload.transaction_date,
            reference_number  = payload.reference_number,
            item_id           = item.id,
            quantity          = payload.quantity,
            balance_after     = new_balance,
            warehouse_id      = payload.warehouse_id,
            employee_id       = employee.id,
            issued_to_name    = employee.full_name,    # snapshot
            department        = employee.department,   # snapshot
            project_name      = payload.project_name,
            notes             = payload.notes,
            processed_by_id   = processed_by_id,
        )
        db.add(tx)
        db.flush()

        CRUDTransaction._check_alerts(db, item)

        _audit(
            db, AuditAction.CREATE, "StockTransaction",
            f"Stock Out: issued {payload.quantity} × '{item.item_name}' "
            f"[{item.item_code}] to '{employee.full_name}' [{employee.employee_no}]"
            f"{' — ' + payload.project_name if payload.project_name else ''}. "
            f"New balance: {new_balance}.",
            user_id=processed_by_id, resource_id=tx.id,
        )
        return tx

    # ── TRANSFER ──────────────────────────────────────────────────────────────
    @staticmethod
    def transfer(
        db: Session,
        payload: TransferCreate,
        processed_by_id: str,
    ) -> StockTransaction:
        """
        Transfer stock from one warehouse to another.
        Item.quantity does not change (physical items move, count stays same).
        Item.warehouse_id is updated to the destination warehouse.
        """
        item = db.query(Item).filter(Item.id == payload.item_id).first()
        if not item:
            raise ValueError(f"Item {payload.item_id} not found.")

        from_wh = db.query(Warehouse).filter(Warehouse.id == payload.from_warehouse_id).first()
        to_wh   = db.query(Warehouse).filter(Warehouse.id == payload.to_warehouse_id).first()
        if not from_wh:
            raise ValueError(f"Source warehouse {payload.from_warehouse_id} not found.")
        if not to_wh:
            raise ValueError(f"Destination warehouse {payload.to_warehouse_id} not found.")
        if item.quantity < payload.quantity:
            raise ValueError(
                f"Only {item.quantity} units of '{item.item_name}' available; "
                f"cannot transfer {payload.quantity}."
            )

        # Move the item to the new warehouse
        item.warehouse_id = payload.to_warehouse_id

        tx = StockTransaction(
            transaction_type           = TransactionType.TRANSFER,
            transaction_date           = payload.transaction_date,
            reference_number           = payload.reference_number,
            item_id                    = item.id,
            quantity                   = payload.quantity,
            balance_after              = item.quantity,  # unchanged
            warehouse_id               = payload.to_warehouse_id,
            transfer_from_warehouse_id = payload.from_warehouse_id,
            notes                      = payload.notes,
            processed_by_id            = processed_by_id,
        )
        db.add(tx)
        db.flush()

        _audit(
            db, AuditAction.CREATE, "StockTransaction",
            f"Transfer: moved {payload.quantity} × '{item.item_name}' "
            f"[{item.item_code}] from '{from_wh.name}' → '{to_wh.name}'.",
            user_id=processed_by_id, resource_id=tx.id,
        )
        return tx

    # ── ADJUSTMENT ────────────────────────────────────────────────────────────
    @staticmethod
    def adjustment(
        db: Session,
        payload: AdjustmentCreate,
        processed_by_id: str,
    ) -> StockTransaction:
        """
        Manual stock correction after a physical stock-take.
        Sets item.quantity to payload.new_quantity directly.
        The difference (positive or negative) is recorded in the transaction.
        """
        item = db.query(Item).filter(Item.id == payload.item_id).first()
        if not item:
            raise ValueError(f"Item {payload.item_id} not found.")

        old_qty = item.quantity
        delta   = payload.new_quantity - old_qty
        item.quantity = payload.new_quantity

        tx = StockTransaction(
            transaction_type = TransactionType.ADJUSTMENT,
            reference_number = payload.reference_number,
            item_id          = item.id,
            quantity         = abs(delta),
            balance_after    = payload.new_quantity,
            warehouse_id     = payload.warehouse_id,
            notes            = payload.notes,
            processed_by_id  = processed_by_id,
        )
        db.add(tx)
        db.flush()

        CRUDTransaction._check_alerts(db, item)

        direction = f"+{delta}" if delta >= 0 else str(delta)
        _audit(
            db, AuditAction.UPDATE, "StockTransaction",
            f"Adjustment: '{item.item_name}' [{item.item_code}] "
            f"{old_qty} → {payload.new_quantity} ({direction}). "
            f"Reason: {payload.notes}",
            user_id=processed_by_id, resource_id=tx.id,
        )
        return tx

    # ── GET / LIST ────────────────────────────────────────────────────────────
    @staticmethod
    def get(db: Session, transaction_id: str) -> Optional[StockTransaction]:
        return db.query(StockTransaction).filter(StockTransaction.id == transaction_id).first()

    @staticmethod
    def list(
        db: Session,
        item_id: Optional[str] = None,
        warehouse_id: Optional[str] = None,
        employee_id: Optional[str] = None,
        transaction_type: Optional[TransactionType] = None,
        date_from: Optional[date] = None,
        date_to: Optional[date] = None,
        skip: int = 0,
        limit: int = 100,
    ) -> List[StockTransaction]:
        """
        Flexible transaction listing — supports all filter combinations
        needed for reports and ledger views.
        """
        q = db.query(StockTransaction)
        if item_id          is not None: q = q.filter(StockTransaction.item_id          == item_id)
        if warehouse_id     is not None: q = q.filter(StockTransaction.warehouse_id     == warehouse_id)
        if employee_id      is not None: q = q.filter(StockTransaction.employee_id      == employee_id)
        if transaction_type is not None: q = q.filter(StockTransaction.transaction_type == transaction_type)
        if date_from:
            q = q.filter(StockTransaction.transaction_date >= datetime.combine(date_from, datetime.min.time()))
        if date_to:
            q = q.filter(StockTransaction.transaction_date <= datetime.combine(date_to, datetime.max.time()))
        return (
            q.order_by(desc(StockTransaction.transaction_date))
            .offset(skip)
            .limit(limit)
            .all()
        )

    @staticmethod
    def get_ledger(
        db: Session,
        item_id: str,
        date_from: Optional[date] = None,
        date_to: Optional[date] = None,
    ) -> List[InventoryLedgerRow]:
        """
        Build the inventory ledger table for a specific item (§4.4).
        Returns rows in chronological order with qty_in / qty_out columns.
        """
        txs = CRUDTransaction.list(
            db, item_id=item_id,
            date_from=date_from, date_to=date_to,
            limit=10_000,
        )
        txs = list(reversed(txs))   # chronological order

        rows: List[InventoryLedgerRow] = []
        for tx in txs:
            is_in  = tx.transaction_type in (TransactionType.STOCK_IN, TransactionType.RETURN)
            is_out = tx.transaction_type in (TransactionType.STOCK_OUT, TransactionType.TRANSFER)

            rows.append(InventoryLedgerRow(
                date             = tx.transaction_date,
                item_name        = tx.item.item_name if tx.item else "",
                item_code        = tx.item.item_code if tx.item else "",
                qty_in           = tx.quantity if is_in  else None,
                qty_out          = tx.quantity if is_out else None,
                balance          = tx.balance_after,
                transaction_type = tx.transaction_type,
                processed_by     = tx.processed_by_user.full_name if tx.processed_by_user else "",
            ))
        return rows


# ══════════════════════════════════════════════════════════════════════════════
# ███  ALERT CRUD
# ══════════════════════════════════════════════════════════════════════════════

class CRUDAlert:

    @staticmethod
    def get(db: Session, alert_id: str) -> Optional[Alert]:
        return db.query(Alert).filter(Alert.id == alert_id).first()

    @staticmethod
    def list_active(db: Session, skip: int = 0, limit: int = 100) -> List[Alert]:
        """Dashboard alert panel — active alerts only, newest first."""
        return (
            db.query(Alert)
            .filter(Alert.status == AlertStatus.ACTIVE)
            .order_by(desc(Alert.created_at))
            .offset(skip)
            .limit(limit)
            .all()
        )

    @staticmethod
    def list_all(
        db: Session,
        item_id: Optional[str] = None,
        alert_type: Optional[AlertType] = None,
        status: Optional[AlertStatus] = None,
        skip: int = 0,
        limit: int = 100,
    ) -> List[Alert]:
        q = db.query(Alert)
        if item_id    is not None: q = q.filter(Alert.item_id    == item_id)
        if alert_type is not None: q = q.filter(Alert.alert_type == alert_type)
        if status     is not None: q = q.filter(Alert.status     == status)
        return q.order_by(desc(Alert.created_at)).offset(skip).limit(limit).all()

    @staticmethod
    def update_status(
        db: Session,
        alert_id: str,
        payload: AlertUpdateStatus,
        actor_id: Optional[str] = None,
    ) -> Optional[Alert]:
        """Resolve or dismiss an alert manually from the dashboard."""
        alert = db.query(Alert).filter(Alert.id == alert_id).first()
        if not alert:
            return None
        alert.status = payload.status
        if payload.status in (AlertStatus.RESOLVED, AlertStatus.DISMISSED):
            alert.resolved_at = datetime.utcnow()
        _audit(
            db, AuditAction.UPDATE, "Alert",
            f"Alert {alert_id} marked as {payload.status}",
            user_id=actor_id, resource_id=alert_id,
        )
        return alert

    @staticmethod
    def count_active(db: Session) -> dict:
        """Return counts by alert type — used in DashboardSummary."""
        low   = db.query(func.count(Alert.id)).filter(
            Alert.status == AlertStatus.ACTIVE,
            Alert.alert_type == AlertType.LOW_STOCK,
        ).scalar() or 0
        out   = db.query(func.count(Alert.id)).filter(
            Alert.status == AlertStatus.ACTIVE,
            Alert.alert_type == AlertType.OUT_OF_STOCK,
        ).scalar() or 0
        return {"low_stock": low, "out_of_stock": out}


# ══════════════════════════════════════════════════════════════════════════════
# ███  AUDIT LOG CRUD
# ══════════════════════════════════════════════════════════════════════════════

class CRUDAuditLog:

    @staticmethod
    def get(db: Session, log_id: str) -> Optional[AuditLog]:
        return db.query(AuditLog).filter(AuditLog.id == log_id).first()

    @staticmethod
    def list(
        db: Session,
        user_id: Optional[str] = None,
        action: Optional[AuditAction] = None,
        resource_type: Optional[str] = None,
        date_from: Optional[date] = None,
        date_to: Optional[date] = None,
        skip: int = 0,
        limit: int = 200,
    ) -> List[AuditLog]:
        """Admin-only: browse the full activity log with optional filters."""
        q = db.query(AuditLog)
        if user_id       is not None: q = q.filter(AuditLog.user_id       == user_id)
        if action        is not None: q = q.filter(AuditLog.action        == action)
        if resource_type is not None: q = q.filter(AuditLog.resource_type == resource_type)
        if date_from:
            q = q.filter(AuditLog.timestamp >= datetime.combine(date_from, datetime.min.time()))
        if date_to:
            q = q.filter(AuditLog.timestamp <= datetime.combine(date_to, datetime.max.time()))
        return (
            q.order_by(desc(AuditLog.timestamp))
            .offset(skip)
            .limit(limit)
            .all()
        )


# ══════════════════════════════════════════════════════════════════════════════
# ███  REPORTS  (§4.8)
# ══════════════════════════════════════════════════════════════════════════════

class CRUDReport:
    """
    All exportable reports described in MECCO WMS Proposal §4.8.
    Each method returns a list of dataclass-style rows ready for
    serialization to JSON or export to Excel.
    """

    @staticmethod
    def daily_stock(db: Session, report_date: date) -> List[DailyStockReportRow]:
        """
        All stock movements (in and out) for a single day.
        One row per transaction, grouped by item.
        """
        start = datetime.combine(report_date, datetime.min.time())
        end   = datetime.combine(report_date, datetime.max.time())

        txs = (
            db.query(StockTransaction)
            .filter(
                StockTransaction.transaction_date >= start,
                StockTransaction.transaction_date <= end,
            )
            .order_by(StockTransaction.transaction_date)
            .all()
        )

        rows = []
        for tx in txs:
            is_in  = tx.transaction_type in (TransactionType.STOCK_IN,  TransactionType.RETURN)
            is_out = tx.transaction_type in (TransactionType.STOCK_OUT, TransactionType.TRANSFER)
            rows.append(DailyStockReportRow(
                date            = report_date,
                item_code       = tx.item.item_code       if tx.item       else "",
                item_name       = tx.item.item_name       if tx.item       else "",
                category        = tx.item.category        if tx.item       else ItemCategory.OTHER,
                warehouse       = tx.warehouse.name       if tx.warehouse  else "",
                qty_in          = tx.quantity if is_in  else 0,
                qty_out         = tx.quantity if is_out else 0,
                closing_balance = tx.balance_after,
                processed_by    = tx.processed_by_user.full_name if tx.processed_by_user else "",
            ))
        return rows

    @staticmethod
    def monthly_usage(db: Session, year: int, month: int) -> List[MonthlyUsageReportRow]:
        """
        Summary of items consumed in a given month.
        Groups stock-out transactions by item and department/project.
        """
        from calendar import monthrange
        last_day = monthrange(year, month)[1]
        start = datetime(year, month, 1)
        end   = datetime(year, month, last_day, 23, 59, 59)

        txs = (
            db.query(StockTransaction)
            .filter(
                StockTransaction.transaction_type == TransactionType.STOCK_OUT,
                StockTransaction.transaction_date >= start,
                StockTransaction.transaction_date <= end,
            )
            .order_by(StockTransaction.item_id)
            .all()
        )

        # Aggregate by (item_id, department, project_name)
        agg: dict = {}
        for tx in txs:
            key = (tx.item_id, tx.department or "", tx.project_name or "")
            if key not in agg:
                agg[key] = {"quantity": 0, "item": tx.item}
            agg[key]["quantity"] += tx.quantity

        month_label = datetime(year, month, 1).strftime("%B %Y")
        rows = []
        for (item_id, dept, proj), v in agg.items():
            item = v["item"]
            if not item:
                continue
            rows.append(MonthlyUsageReportRow(
                month        = month_label,
                item_code    = item.item_code,
                item_name    = item.item_name,
                department   = dept or None,
                project_name = proj or None,
                total_issued = v["quantity"],
                unit         = item.unit,
            ))
        return sorted(rows, key=lambda r: r.item_name)

    @staticmethod
    def low_stock(db: Session) -> List[LowStockReportRow]:
        """
        All items currently at or below their minimum stock level.
        Sorted by deficit (largest shortage first).
        """
        items = (
            db.query(Item)
            .filter(
                Item.is_active  == True,                # noqa: E712
                Item.quantity   <= Item.minimum_stock_level,
            )
            .all()
        )
        rows = []
        for item in items:
            rows.append(LowStockReportRow(
                item_code           = item.item_code,
                item_name           = item.item_name,
                category            = item.category,
                warehouse           = item.warehouse.name if item.warehouse else "",
                current_qty         = item.quantity,
                minimum_stock_level = item.minimum_stock_level,
                deficit             = item.minimum_stock_level - item.quantity,
            ))
        return sorted(rows, key=lambda r: r.deficit, reverse=True)

    @staticmethod
    def supplier_report(db: Session, supplier_id: Optional[str] = None) -> List[SupplierReportRow]:
        """
        History of items received from each supplier.
        Optionally filtered to a single supplier.
        """
        q = (
            db.query(
                Supplier.name.label("supplier_name"),
                Item.item_code,
                Item.item_name,
                func.sum(StockTransaction.quantity).label("total_received"),
                func.max(StockTransaction.transaction_date).label("last_received_at"),
            )
            .join(StockTransaction, StockTransaction.supplier_id == Supplier.id)
            .join(Item, Item.id == StockTransaction.item_id)
            .filter(StockTransaction.transaction_type == TransactionType.STOCK_IN)
        )
        if supplier_id:
            q = q.filter(Supplier.id == supplier_id)

        results = (
            q.group_by(Supplier.name, Item.item_code, Item.item_name)
            .order_by(Supplier.name, Item.item_name)
            .all()
        )
        return [
            SupplierReportRow(
                supplier_name    = r.supplier_name,
                item_code        = r.item_code,
                item_name        = r.item_name,
                total_received   = r.total_received or 0,
                last_received_at = r.last_received_at,
            )
            for r in results
        ]

    @staticmethod
    def item_movement(
        db: Session,
        item_id: str,
        date_from: Optional[date] = None,
        date_to: Optional[date] = None,
    ) -> List[ItemMovementReportRow]:
        """
        Complete transaction history for a specific item — the full movement report (§4.8).
        """
        txs = CRUDTransaction.list(
            db, item_id=item_id,
            date_from=date_from, date_to=date_to,
            limit=10_000,
        )
        txs = list(reversed(txs))   # oldest first for a clean ledger

        return [
            ItemMovementReportRow(
                date             = tx.transaction_date,
                transaction_type = tx.transaction_type,
                quantity         = tx.quantity,
                balance_after    = tx.balance_after,
                reference_number = tx.reference_number,
                issued_to_name   = tx.issued_to_name,
                project_name     = tx.project_name,
                warehouse        = tx.warehouse.name       if tx.warehouse       else "",
                processed_by     = tx.processed_by_user.full_name if tx.processed_by_user else "",
            )
            for tx in txs
        ]


# ══════════════════════════════════════════════════════════════════════════════
# ███  DASHBOARD  (§4.9)
# ══════════════════════════════════════════════════════════════════════════════

class CRUDDashboard:
    """
    Aggregated data for the Manager / Admin dashboard.
    All queries run in a single pass — designed to be fast on startup.
    """

    @staticmethod
    def get_summary(db: Session) -> DashboardSummary:
        """
        Build the full dashboard payload including:
          - KPI counts (total items, low stock, out of stock)
          - Stock by category
          - Stock by warehouse
          - Top 10 most issued items (last 30 days)
          - 10 most recent transactions
        """
        # ── KPI counts ───────────────────────────────────────────────────────
        total_items = db.query(func.count(Item.id)).filter(Item.is_active == True).scalar() or 0  # noqa: E712
        alert_counts = CRUDAlert.count_active(db)

        # ── Stock by category ─────────────────────────────────────────────────
        cat_rows = (
            db.query(
                Item.category,
                func.count(Item.id).label("total_items"),
                func.sum(Item.quantity).label("total_qty"),
            )
            .filter(Item.is_active == True)            # noqa: E712
            .group_by(Item.category)
            .all()
        )
        stock_by_category = [
            StockByCategory(
                category    = r.category,
                total_items = r.total_items,
                total_qty   = r.total_qty or 0,
            )
            for r in cat_rows
        ]

        # ── Stock by warehouse ────────────────────────────────────────────────
        wh_rows = (
            db.query(
                Warehouse.name.label("warehouse"),
                func.count(Item.id).label("total_items"),
                func.sum(Item.quantity).label("total_qty"),
            )
            .join(Item, Item.warehouse_id == Warehouse.id)
            .filter(Item.is_active == True, Warehouse.is_active == True)   # noqa: E712
            .group_by(Warehouse.name)
            .all()
        )
        stock_by_warehouse = [
            StockByWarehouse(
                warehouse   = r.warehouse,
                total_items = r.total_items,
                total_qty   = r.total_qty or 0,
            )
            for r in wh_rows
        ]

        # ── Top 10 most issued items (last 30 days) ───────────────────────────
        cutoff = datetime.utcnow() - timedelta(days=30)
        top_rows = (
            db.query(
                Item.item_code,
                Item.item_name,
                Item.unit,
                func.sum(StockTransaction.quantity).label("total_issued"),
            )
            .join(StockTransaction, StockTransaction.item_id == Item.id)
            .filter(
                StockTransaction.transaction_type == TransactionType.STOCK_OUT,
                StockTransaction.transaction_date >= cutoff,
            )
            .group_by(Item.item_code, Item.item_name, Item.unit)
            .order_by(desc("total_issued"))
            .limit(10)
            .all()
        )
        top_used_items = [
            TopUsedItem(
                item_code    = r.item_code,
                item_name    = r.item_name,
                total_issued = r.total_issued or 0,
                unit         = r.unit,
            )
            for r in top_rows
        ]

        # ── 10 most recent transactions ───────────────────────────────────────
        recent_txs = (
            db.query(StockTransaction)
            .order_by(desc(StockTransaction.transaction_date))
            .limit(10)
            .all()
        )
        from schemas import StockTransactionResponse
        recent = [StockTransactionResponse.model_validate(tx) for tx in recent_txs]

        return DashboardSummary(
            total_items_count         = total_items,
            total_low_stock_alerts    = alert_counts["low_stock"],
            total_out_of_stock_alerts = alert_counts["out_of_stock"],
            stock_by_category         = stock_by_category,
            stock_by_warehouse        = stock_by_warehouse,
            top_used_items            = top_used_items,
            recent_transactions       = recent,
        )


# ══════════════════════════════════════════════════════════════════════════════
# ███  MODULE-LEVEL CONVENIENCE INSTANCES
# ══════════════════════════════════════════════════════════════════════════════
# Import and use like:
#   from crud import user, employee, transaction, report, dashboard
#
user        = CRUDUser
warehouse   = CRUDWarehouse
supplier    = CRUDSupplier
item        = CRUDItem
employee    = CRUDEmployee
transaction = CRUDTransaction
alert       = CRUDAlert
audit_log   = CRUDAuditLog
report      = CRUDReport
dashboard   = CRUDDashboard
# ──────────────────────────────────────────────────────────────────────────────
# EMAIL ALERT SETTINGS CRUD
# ──────────────────────────────────────────────────────────────────────────────
class CRUDAlertSettings:
    """Manage `EmailAlertSetting` rows used to control who receives alert emails."""

    @staticmethod
    def create(db: Session, payload, actor_id: Optional[str] = None):
        data = payload.model_dump()
        from models import EmailAlertSetting
        s = EmailAlertSetting(**data)
        db.add(s)
        db.flush()
        _audit(
            db, AuditAction.CREATE, "EmailAlertSetting",
            f"Created email alert setting {s.id}",
            user_id=actor_id, resource_id=s.id,
        )
        return s

    @staticmethod
    def list(db: Session, skip: int = 0, limit: int = 100):
        from models import EmailAlertSetting
        return db.query(EmailAlertSetting).order_by(EmailAlertSetting.created_at).offset(skip).limit(limit).all()

    @staticmethod
    def get(db: Session, setting_id: str):
        from models import EmailAlertSetting
        return db.query(EmailAlertSetting).filter(EmailAlertSetting.id == setting_id).first()

    @staticmethod
    def update(db: Session, setting_id: str, payload, actor_id: Optional[str] = None):
        from models import EmailAlertSetting
        s = db.query(EmailAlertSetting).filter(EmailAlertSetting.id == setting_id).first()
        if not s:
            return None
        data = payload.model_dump(exclude_unset=True)
        for field, value in data.items():
            setattr(s, field, value)
        _audit(
            db, AuditAction.UPDATE, "EmailAlertSetting",
            f"Updated email alert setting {setting_id}: {list(data.keys())}",
            user_id=actor_id, resource_id=setting_id,
        )
        return s

    @staticmethod
    def delete(db: Session, setting_id: str, actor_id: Optional[str] = None):
        from models import EmailAlertSetting
        s = db.query(EmailAlertSetting).filter(EmailAlertSetting.id == setting_id).first()
        if not s:
            return None
        db.delete(s)
        _audit(
            db, AuditAction.DELETE, "EmailAlertSetting",
            f"Deleted email alert setting {setting_id}",
            user_id=actor_id, resource_id=setting_id,
        )
        return True


alert_settings = CRUDAlertSettings
# New CRUD instance for alert settings will be added further down
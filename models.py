"""
╔══════════════════════════════════════════════════════════════════════════════╗
║         MECCO — Warehouse Management System (WMS)                          ║
║         models.py — SQLAlchemy ORM Models (Database Tables)                ║
║                                                                              ║
║         Prepared by: Ismail Makame Ali                                      ║
║         Organization: Mwananchi Engineering & Contracting Company Ltd       ║
║         Ref: MECCO-WMS-001 | Date: 13 March 2026                           ║
╚══════════════════════════════════════════════════════════════════════════════╝

Tables defined here:
  1. users              → System login accounts (Admin, Store Keeper, Manager)
  2. warehouses         → Physical warehouse locations
  3. suppliers          → Vendor / supplier directory
  4. items              → Master inventory item registry
  5. employees          → Technicians & field staff (no system login)
  6. stock_transactions → Every stock movement — in, out, transfer, adjustment
  7. alerts             → Low-stock and out-of-stock notifications
  8. audit_logs         → Permanent activity log for accountability

Relationships summary:
  User          ──< StockTransaction (processed_by)
  User          ──< AuditLog
  Warehouse     ──< Item
  Warehouse     ──< StockTransaction (warehouse_id)
  Warehouse     ──< StockTransaction (transfer_from_warehouse_id)
  Supplier      ──< Item
  Supplier      ──< StockTransaction
  Item          ──< StockTransaction
  Item          ──< Alert
  Employee      ──< StockTransaction (employee_id)
"""

# ──────────────────────────────────────────────────────────────────────────────
# IMPORTS
# ──────────────────────────────────────────────────────────────────────────────
import enum
from datetime import datetime, date

from sqlalchemy import (
    Boolean, Column, Date, DateTime, Enum as SAEnum,
    ForeignKey, Integer, Numeric, String, Text, event,
)
from sqlalchemy.orm import relationship

from database import Base, generate_uuid, engine


# ══════════════════════════════════════════════════════════════════════════════
# ███  ENUMERATIONS
# ══════════════════════════════════════════════════════════════════════════════

class UserRole(str, enum.Enum):
    """System access roles — MECCO WMS Proposal §3.2"""
    ADMIN        = "admin"         # Full system access
    STORE_KEEPER = "store_keeper"  # Operational: stock in/out, label printing
    MANAGER      = "manager"       # Read-only: dashboard, reports


class ItemCategory(str, enum.Enum):
    """Inventory item categories — MECCO WMS Proposal §4.1"""
    ELECTRICAL        = "Electrical"
    TOOLS             = "Tools"
    SPARE_PARTS       = "Spare Parts"
    NETWORK_EQUIPMENT = "Network Equipment"
    OTHER             = "Other"


class StockUnit(str, enum.Enum):
    """Units of measurement for stock quantities"""
    PIECES = "pcs"
    BOX    = "box"
    METER  = "meter"
    KG     = "kg"
    LITER  = "liter"
    SET    = "set"
    ROLL   = "roll"


class TransactionType(str, enum.Enum):
    """Types of stock movement transactions"""
    STOCK_IN    = "stock_in"    # Items received from supplier
    STOCK_OUT   = "stock_out"   # Items issued to employee / project
    TRANSFER    = "transfer"    # Items moved between warehouses
    ADJUSTMENT  = "adjustment"  # Manual correction after stock-take
    RETURN      = "return"      # Items returned to warehouse


class AlertType(str, enum.Enum):
    """Conditions that trigger an automatic alert"""
    LOW_STOCK    = "low_stock"     # quantity < minimum_stock_level
    OUT_OF_STOCK = "out_of_stock"  # quantity == 0
    EXPIRY       = "expiry"        # item nearing expiry date (future use)


class AlertStatus(str, enum.Enum):
    ACTIVE    = "active"     # Alert is live on dashboard
    RESOLVED  = "resolved"   # Stock has been replenished
    DISMISSED = "dismissed"  # Manually dismissed by manager


class AuditAction(str, enum.Enum):
    """Action types recorded in the audit log — MECCO WMS Proposal §4.10"""
    CREATE = "CREATE"
    UPDATE = "UPDATE"
    DELETE = "DELETE"
    LOGIN  = "LOGIN"
    LOGOUT = "LOGOUT"
    EXPORT = "EXPORT"
    PRINT  = "PRINT"


class EmploymentStatus(str, enum.Enum):
    """Current employment status of a field technician / employee"""
    ACTIVE     = "active"      # Currently working — can receive items
    ON_LEAVE   = "on_leave"    # Temporarily absent
    SUSPENDED  = "suspended"   # Blocked from receiving items
    TERMINATED = "terminated"  # No longer with MECCO


class Gender(str, enum.Enum):
    MALE        = "male"
    FEMALE      = "female"
    UNSPECIFIED = "unspecified"


# ══════════════════════════════════════════════════════════════════════════════
# ███  ORM MODELS
# ══════════════════════════════════════════════════════════════════════════════

# ──────────────────────────────────────────────────────────────────────────────
# 1. USER
# ──────────────────────────────────────────────────────────────────────────────
class User(Base):
    """
    System login accounts for WMS users.

    Only three roles exist (§3.2):
      - Admin       : Full access — users, settings, audit logs
      - Store Keeper: Day-to-day stock operations — stock in/out, label printing
      - Manager     : Read-only — dashboard, reports, analytics

    Technicians and field staff are stored in the Employee table — they do NOT
    have a system login.
    """
    __tablename__ = "users"

    id              = Column(String,   primary_key=True, default=generate_uuid)
    full_name       = Column(String(120), nullable=False)
    username        = Column(String(60),  unique=True, nullable=False, index=True)
    email           = Column(String(180), unique=True, nullable=False, index=True)
    hashed_password = Column(String(255), nullable=False)
    role            = Column(SAEnum(UserRole), nullable=False, default=UserRole.STORE_KEEPER)
    is_active       = Column(Boolean,  default=True,  nullable=False)
    created_at      = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at      = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    last_login_at   = Column(DateTime, nullable=True)

    # Relationships
    stock_transactions_processed = relationship(
        "StockTransaction",
        back_populates="processed_by_user",
        foreign_keys="StockTransaction.processed_by_id",
    )
    audit_logs = relationship("AuditLog", back_populates="user")

    def __repr__(self) -> str:
        return f"<User {self.username} [{self.role}]>"


# ──────────────────────────────────────────────────────────────────────────────
# 2. WAREHOUSE
# ──────────────────────────────────────────────────────────────────────────────
class Warehouse(Base):
    """
    Physical warehouse / store locations managed by MECCO (§4.7).

    Default locations:
      - Main Warehouse
      - Spare Parts Store
      - Tools Store
      - Site Warehouse

    Additional warehouses can be added by Admin. Each item belongs to one
    warehouse; transfers between warehouses are recorded as TRANSFER transactions.
    """
    __tablename__ = "warehouses"

    id          = Column(String,   primary_key=True, default=generate_uuid)
    name        = Column(String(120), unique=True, nullable=False)
    location    = Column(String(255), nullable=True)   # Physical address or site name
    description = Column(Text,     nullable=True)
    is_active   = Column(Boolean,  default=True, nullable=False)
    created_at  = Column(DateTime, default=datetime.utcnow, nullable=False)

    # Relationships
    items = relationship("Item", back_populates="warehouse")
    transactions_in = relationship(
        "StockTransaction",
        back_populates="warehouse",
        foreign_keys="StockTransaction.warehouse_id",
    )
    transfers_from = relationship(
        "StockTransaction",
        back_populates="transfer_from_warehouse",
        foreign_keys="StockTransaction.transfer_from_warehouse_id",
    )

    def __repr__(self) -> str:
        return f"<Warehouse {self.name}>"


# ──────────────────────────────────────────────────────────────────────────────
# 3. SUPPLIER
# ──────────────────────────────────────────────────────────────────────────────
class Supplier(Base):
    """
    Vendor / supplier directory.

    Linked to Item (preferred supplier) and StockTransaction (actual delivery).
    Used to generate the Supplier Report (§4.8).
    """
    __tablename__ = "suppliers"

    id           = Column(String,   primary_key=True, default=generate_uuid)
    name         = Column(String(200), unique=True, nullable=False, index=True)
    contact_name = Column(String(120), nullable=True)
    email        = Column(String(180), nullable=True)
    phone        = Column(String(30),  nullable=True)
    address      = Column(Text,     nullable=True)
    is_active    = Column(Boolean,  default=True, nullable=False)
    created_at   = Column(DateTime, default=datetime.utcnow, nullable=False)

    # Relationships
    items        = relationship("Item",             back_populates="supplier")
    transactions = relationship("StockTransaction", back_populates="supplier")

    def __repr__(self) -> str:
        return f"<Supplier {self.name}>"


# ──────────────────────────────────────────────────────────────────────────────
# 4. ITEM
# ──────────────────────────────────────────────────────────────────────────────
class Item(Base):
    """
    Master inventory record for every stock item managed by MECCO (§4.1).

    The `quantity` column is always the current stock level. It is updated
    automatically on every StockTransaction — never edit it directly.

    The `item_code` (e.g. ITM-00345) is auto-generated on insert via the
    SQLAlchemy event `auto_generate_item_code` defined at the bottom of this file.

    Label printing fields (§4.6):
      purchase_request_no  → internal PR number (e.g. "4287")
      purchase_order_no    → supplier PO number (e.g. "1000")
      asset_id             → asset tag (e.g. "104.0234")
      bin_location         → rack/bin label (e.g. "BIN: RACK B2-4")
    """
    __tablename__ = "items"

    id    = Column(String, primary_key=True, default=generate_uuid)

    # --- Identification ---
    item_code           = Column(String(30),  unique=True, nullable=False, index=True)
    item_name           = Column(String(200), nullable=False, index=True)
    description         = Column(Text,        nullable=True)
    category            = Column(SAEnum(ItemCategory), nullable=False)
    unit                = Column(SAEnum(StockUnit),    nullable=False, default=StockUnit.PIECES)
    barcode             = Column(String(100), unique=True, nullable=True, index=True)

    # --- Stock levels ---
    quantity            = Column(Integer, nullable=False, default=0)
    minimum_stock_level = Column(Integer, nullable=False, default=0)

    # --- Warehouse location ---
    warehouse_id        = Column(String, ForeignKey("warehouses.id"), nullable=False)
    shelf               = Column(String(50), nullable=True)   # e.g. "B2"
    rack                = Column(String(50), nullable=True)   # e.g. "Rack B2-4"
    bin_location        = Column(String(50), nullable=True)   # e.g. "BIN: RACK B2-4"

    # --- Purchase reference (label printing §4.6) ---
    purchase_request_no = Column(String(50), nullable=True)
    purchase_order_no   = Column(String(50), nullable=True)
    asset_id            = Column(String(50), nullable=True)

    # --- Supplier ---
    supplier_id         = Column(String, ForeignKey("suppliers.id"), nullable=True)

    # --- Costing (optional — for valuation reports) ---
    unit_cost           = Column(Numeric(14, 2), nullable=True)

    # --- Metadata ---
    is_active           = Column(Boolean,  default=True, nullable=False)
    created_at          = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at          = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationships
    warehouse    = relationship("Warehouse",        back_populates="items")
    supplier     = relationship("Supplier",         back_populates="items")
    transactions = relationship("StockTransaction", back_populates="item")
    alerts       = relationship("Alert",            back_populates="item")

    def __repr__(self) -> str:
        return f"<Item {self.item_code} — {self.item_name} qty={self.quantity}>"


# ──────────────────────────────────────────────────────────────────────────────
# 5. EMPLOYEE  (Technicians & Field Staff)
# ──────────────────────────────────────────────────────────────────────────────
class Employee(Base):
    """
    MECCO technicians and field staff who receive items from the warehouse.

    Design decisions (§3.2 & §4.3):
      ✔  Employees do NOT log into the WMS — no username / password.
      ✔  The Store Keeper selects an employee from a dropdown when issuing items.
      ✔  Scanning any barcoded item returns the last employee it was issued to.
      ✔  Only ACTIVE employees can receive new stock-out transactions.
      ✘  SUSPENDED / TERMINATED employees are blocked from receiving items.

    Identity fields:
      national_id   → Tanzania NIDA card number (unique identity verification)
      zanzibar_id   → Zanzibar resident ID for local compliance (e.g. ZNZ-12345678)

    HR fields:
      emergency_contact_name / phone → required for site safety compliance
      certifications                 → trade qualifications held by the employee
      photo_url                      → path or URL to uploaded profile photo
    """
    __tablename__ = "employees"

    id   = Column(String, primary_key=True, default=generate_uuid)

    # --- Identity ---
    employee_no   = Column(String(20),  unique=True, nullable=False, index=True)
    # Auto-generated as EMP-001, EMP-002 … if left blank on create.
    full_name     = Column(String(120), nullable=False, index=True)
    gender        = Column(SAEnum(Gender), nullable=False, default=Gender.UNSPECIFIED)
    date_of_birth = Column(Date,        nullable=True)
    national_id   = Column(String(50),  unique=True, nullable=True)
    zanzibar_id   = Column(String(50),  unique=True, nullable=True)

    # --- Contact ---
    phone                   = Column(String(30),  nullable=True)
    email                   = Column(String(180), nullable=True)
    address                 = Column(Text,        nullable=True)
    emergency_contact_name  = Column(String(120), nullable=True)
    emergency_contact_phone = Column(String(30),  nullable=True)

    # --- Employment ---
    department        = Column(String(100), nullable=True)
    # e.g. "Electrical", "Network", "Civil Engineering", "ICT"
    job_title         = Column(String(100), nullable=True)
    # e.g. "Senior Technician", "Field Engineer", "Electrician"
    employment_status = Column(
        SAEnum(EmploymentStatus),
        nullable=False,
        default=EmploymentStatus.ACTIVE,
    )
    date_joined = Column(Date, nullable=True)
    date_left   = Column(Date, nullable=True)
    # Populated when employment_status is set to TERMINATED.

    # --- Qualifications & notes ---
    certifications = Column(Text, nullable=True)
    # Comma-separated: "IEE Wiring Regulations, OSHA Safety, Fiber Splicing"
    notes          = Column(Text, nullable=True)

    # --- Profile photo ---
    photo_url = Column(String(500), nullable=True)
    # Relative file path or full URL to uploaded photo.

    # --- Metadata ---
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationships
    issued_transactions = relationship(
        "StockTransaction",
        back_populates="employee",
        foreign_keys="StockTransaction.employee_id",
    )

    def __repr__(self) -> str:
        return f"<Employee {self.employee_no} — {self.full_name} [{self.employment_status}]>"


# ──────────────────────────────────────────────────────────────────────────────
# 6. STOCK TRANSACTION
# ──────────────────────────────────────────────────────────────────────────────
class StockTransaction(Base):
    """
    Permanent record of every inventory movement (§4.4).

    Every stock_in, stock_out, transfer, adjustment, and return creates one row.
    The `balance_after` column is a snapshot of the item's quantity immediately
    after this transaction — this lets you reconstruct the full ledger for any
    item at any point in time.

    Sample ledger view:
      Date       | Item          | Qty In | Qty Out | Balance | By
      12/03/2026 | Router Cisco  | 20     | —       | 20      | Hassan
      13/03/2026 | Router Cisco  | —      | 2       | 18      | Hassan
      13/03/2026 | Network Cable | —      | 10      | 40      | Hassan

    Key column notes:
      employee_id      → FK to employees.id — set on STOCK_OUT only.
      issued_to_name   → Snapshot of employee.full_name at time of issue.
      department       → Snapshot of employee.department (can be overridden).
      processed_by_id  → FK to users.id — the Store Keeper who recorded this.
    """
    __tablename__ = "stock_transactions"

    id               = Column(String, primary_key=True, default=generate_uuid)
    transaction_type = Column(SAEnum(TransactionType), nullable=False)
    transaction_date = Column(DateTime, default=datetime.utcnow, nullable=False, index=True)
    reference_number = Column(String(80), nullable=True, index=True)
    # Invoice number, delivery note ref, or internal request number.

    # --- Item & quantity ---
    item_id      = Column(String,  ForeignKey("items.id"), nullable=False)
    quantity     = Column(Integer, nullable=False)
    # Always a positive integer — direction is implied by transaction_type.
    balance_after = Column(Integer, nullable=False)
    # item.quantity AFTER this transaction is committed.

    # --- Warehouse ---
    warehouse_id               = Column(String, ForeignKey("warehouses.id"), nullable=False)
    transfer_from_warehouse_id = Column(String, ForeignKey("warehouses.id"), nullable=True)
    # Source warehouse — only set for TRANSFER transactions.

    # --- Supplier (STOCK_IN only) ---
    supplier_id              = Column(String, ForeignKey("suppliers.id"), nullable=True)
    invoice_or_delivery_note = Column(String(255), nullable=True)
    # File path or URL to the uploaded delivery note / invoice document.

    # --- Issuance (STOCK_OUT only) ---
    employee_id    = Column(String, ForeignKey("employees.id"), nullable=True)
    # FK to Employee — the technician who received the items.
    # Nullable: Stock In / Transfer / Adjustment have no recipient employee.
    issued_to_name = Column(String(120), nullable=True)
    # Snapshot of employee.full_name auto-filled at the time of issue.
    department     = Column(String(100), nullable=True)
    # Snapshot of employee.department — can be overridden per transaction.
    project_name   = Column(String(200), nullable=True)

    # --- Notes ---
    notes = Column(Text, nullable=True)

    # --- Processor ---
    processed_by_id = Column(String, ForeignKey("users.id"), nullable=False)
    # The Store Keeper user who recorded this transaction.

    # Relationships
    item = relationship("Item", back_populates="transactions")
    warehouse = relationship(
        "Warehouse",
        back_populates="transactions_in",
        foreign_keys=[warehouse_id],
    )
    transfer_from_warehouse = relationship(
        "Warehouse",
        back_populates="transfers_from",
        foreign_keys=[transfer_from_warehouse_id],
    )
    supplier = relationship("Supplier", back_populates="transactions")
    employee = relationship(
        "Employee",
        back_populates="issued_transactions",
        foreign_keys=[employee_id],
    )
    processed_by_user = relationship(
        "User",
        back_populates="stock_transactions_processed",
        foreign_keys=[processed_by_id],
    )

    def __repr__(self) -> str:
        return f"<StockTransaction {self.transaction_type} qty={self.quantity} @ {self.transaction_date}>"


# ──────────────────────────────────────────────────────────────────────────────
# 7. ALERT
# ──────────────────────────────────────────────────────────────────────────────
class Alert(Base):
    """
    System-generated stock alerts (§4.5).

    Raised automatically when:
      - item.quantity drops below item.minimum_stock_level  → LOW_STOCK
      - item.quantity reaches zero                          → OUT_OF_STOCK

    Visible on the Manager and Admin dashboard. Can also trigger email
    notifications (configured in app settings).

    Example message:
      "Network Cable stock is below 5 pcs — please reorder."
    """
    __tablename__ = "alerts"

    id          = Column(String, primary_key=True, default=generate_uuid)
    alert_type  = Column(SAEnum(AlertType),   nullable=False)
    item_id     = Column(String, ForeignKey("items.id"), nullable=False)
    message     = Column(Text,    nullable=False)
    threshold   = Column(Integer, nullable=True)
    # The minimum_stock_level value that triggered this alert.
    current_qty = Column(Integer, nullable=False)
    # The item's quantity at the moment this alert was raised.
    status      = Column(SAEnum(AlertStatus), nullable=False, default=AlertStatus.ACTIVE)
    created_at  = Column(DateTime, default=datetime.utcnow, nullable=False)
    resolved_at = Column(DateTime, nullable=True)

    # Relationships
    item = relationship("Item", back_populates="alerts")

    def __repr__(self) -> str:
        return f"<Alert [{self.alert_type}] item={self.item_id} qty={self.current_qty}>"


# ──────────────────────────────────────────────────────────────────────────────
# 9. EMAIL ALERT SETTINGS
# ──────────────────────────────────────────────────────────────────────────────
class EmailAlertSetting(Base):
    """
    Stores who should receive email notifications for alerts and whether
    email notifications are enabled. Allows filtering per warehouse or
    per category. Recipients are stored as a comma-separated list of emails.
    """
    __tablename__ = "email_alert_settings"

    id           = Column(String, primary_key=True, default=generate_uuid)
    enabled      = Column(Boolean, default=True, nullable=False)
    warehouse_id = Column(String, ForeignKey("warehouses.id"), nullable=True)
    category     = Column(SAEnum(ItemCategory), nullable=True)
    recipients   = Column(Text, nullable=True)
    created_at   = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at   = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationships
    warehouse = relationship("Warehouse")

    def __repr__(self) -> str:
        return f"<EmailAlertSetting enabled={self.enabled} warehouse={self.warehouse_id} category={self.category}>"


# ──────────────────────────────────────────────────────────────────────────────
# 8. AUDIT LOG
# ──────────────────────────────────────────────────────────────────────────────
class AuditLog(Base):
    """
    Tamper-evident log of every system action (§4.10).

    Every create, update, delete, login, logout, export, and print action
    is recorded here with the date, time, user, and a plain-English description.

    Sample entries:
      12/03/2026 09:14 | Store Keeper | Received 20 Routers from supplier (Stock In)
      12/03/2026 11:30 | Store Keeper | Issued 2 Routers to Technician Ali — Project X
      13/03/2026 08:05 | Admin        | Created new user account for Store Keeper 2
      13/03/2026 14:20 | Manager      | Exported Monthly Usage Report — February 2026
    """
    __tablename__ = "audit_logs"

    id            = Column(String, primary_key=True, default=generate_uuid)
    timestamp     = Column(DateTime, default=datetime.utcnow, nullable=False, index=True)
    user_id       = Column(String, ForeignKey("users.id"), nullable=True)
    # Nullable: system-generated events (e.g. auto-alerts) have no user.
    action        = Column(SAEnum(AuditAction), nullable=False)
    resource_type = Column(String(80), nullable=False)
    # The model / table affected: "Item", "StockTransaction", "User", "Report"
    resource_id   = Column(String,  nullable=True)
    # Primary key of the affected record (if applicable).
    description   = Column(Text,    nullable=False)
    # Plain-English summary: "Received 20 Routers from Zanzibar Tech Supplies"
    ip_address    = Column(String(45), nullable=True)
    # Client IP address — supports both IPv4 and IPv6.

    # Relationships
    user = relationship("User", back_populates="audit_logs")

    def __repr__(self) -> str:
        return f"<AuditLog [{self.action}] {self.resource_type} @ {self.timestamp}>"


# ══════════════════════════════════════════════════════════════════════════════
# ███  SQLALCHEMY EVENTS — Auto-generate codes on insert
# ══════════════════════════════════════════════════════════════════════════════

@event.listens_for(Item, "before_insert")
def auto_generate_item_code(mapper, connection, target: Item) -> None:
    """
    Generate ITM-XXXXX item code if none is provided.
    Runs inside the INSERT transaction — safe from race conditions on SQLite.
    For high-concurrency PostgreSQL, use a DB sequence instead.
    """
    if not target.item_code:
        from sqlalchemy import text
        result = connection.execute(text("SELECT COUNT(*) FROM items"))
        count  = result.scalar() or 0
        target.item_code = f"ITM-{(count + 1):05d}"


@event.listens_for(Employee, "before_insert")
def auto_generate_employee_no(mapper, connection, target: Employee) -> None:
    """
    Generate EMP-XXX employee number if none is provided.
    """
    if not target.employee_no:
        from sqlalchemy import text
        result = connection.execute(text("SELECT COUNT(*) FROM employees"))
        count  = result.scalar() or 0
        target.employee_no = f"EMP-{(count + 1):03d}"


# ══════════════════════════════════════════════════════════════════════════════
# ███  STANDALONE ENTRY POINT
# ══════════════════════════════════════════════════════════════════════════════
if __name__ == "__main__":
    print("🔧  Creating all MECCO WMS tables …")
    Base.metadata.create_all(bind=engine)
    print("""
╔══════════════════════════════════════════════════════════════╗
║  Tables created:                                             ║
║    ✔  users                                                  ║
║    ✔  warehouses                                             ║
║    ✔  suppliers                                              ║
║    ✔  items                                                  ║
║    ✔  employees                                              ║
║    ✔  stock_transactions                                     ║
║    ✔  alerts                                                 ║
║    ✔  audit_logs                                             ║
╚══════════════════════════════════════════════════════════════╝
    """)
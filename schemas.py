"""
╔══════════════════════════════════════════════════════════════════════════════╗
║         MECCO — Warehouse Management System (WMS)                          ║
║         schemas.py — Pydantic v2 Request & Response Schemas                ║
║                                                                              ║
║         Prepared by: Ismail Makame Ali                                      ║
║         Organization: Mwananchi Engineering & Contracting Company Ltd       ║
║         Ref: MECCO-WMS-001 | Date: 13 March 2026                           ║
╚══════════════════════════════════════════════════════════════════════════════╝

Naming convention:
  <Entity>Base     → Shared fields (inherited by Create and Response)
  <Entity>Create   → POST body — fields needed to create a record
  <Entity>Update   → PATCH body — all fields optional for partial updates
  <Entity>Response → GET response — includes id, timestamps, computed fields

Schema groups:
  ─ Auth          : LoginRequest, TokenResponse, PasswordChange
  ─ User          : UserBase, UserCreate, UserUpdate, UserResponse
  ─ Employee      : EmployeeBase, EmployeeCreate, EmployeeUpdate,
                    EmployeeResponse, EmployeeSummary, EmployeeItemHistory
  ─ Warehouse     : WarehouseBase, WarehouseCreate, WarehouseUpdate, WarehouseResponse
  ─ Supplier      : SupplierBase, SupplierCreate, SupplierUpdate, SupplierResponse
  ─ Item          : ItemBase, ItemCreate, ItemUpdate, ItemResponse, ItemLabelSchema
  ─ Transactions  : StockInCreate, StockOutCreate, TransferCreate,
                    AdjustmentCreate, StockTransactionResponse, InventoryLedgerRow
  ─ Alerts        : AlertResponse, AlertUpdateStatus
  ─ Audit         : AuditLogResponse
  ─ Reports       : DailyStockReportRow, MonthlyUsageReportRow, LowStockReportRow,
                    SupplierReportRow, ItemMovementReportRow
  ─ Dashboard     : StockByCategory, StockByWarehouse, TopUsedItem, DashboardSummary
"""

# ──────────────────────────────────────────────────────────────────────────────
# IMPORTS
# ──────────────────────────────────────────────────────────────────────────────
from datetime import datetime, date
from decimal import Decimal
from typing import List, Optional

from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator

# Import enums from models so schemas and ORM share the same definitions.
from models import (
    UserRole,
    ItemCategory,
    StockUnit,
    TransactionType,
    AlertType,
    AlertStatus,
    AuditAction,
    EmploymentStatus,
    Gender,
)


# ══════════════════════════════════════════════════════════════════════════════
# ███  AUTH SCHEMAS
# ══════════════════════════════════════════════════════════════════════════════

class LoginRequest(BaseModel):
    """POST /auth/login"""
    username : str = Field(..., min_length=3)
    password : str = Field(..., min_length=1)


class TokenResponse(BaseModel):
    """Response returned after a successful login."""
    access_token : str
    token_type   : str = "bearer"
    expires_in   : int          # seconds until the token expires
    user         : "UserResponse"


class PasswordChange(BaseModel):
    """POST /auth/change-password"""
    current_password : str = Field(..., min_length=1)
    new_password     : str = Field(..., min_length=8)


# ══════════════════════════════════════════════════════════════════════════════
# ███  USER SCHEMAS
# ══════════════════════════════════════════════════════════════════════════════

class UserBase(BaseModel):
    full_name : str      = Field(..., min_length=2, max_length=120, examples=["Hassan Juma"])
    username  : str      = Field(..., min_length=3, max_length=60,  examples=["hassan.juma"])
    email     : EmailStr
    role      : UserRole = UserRole.STORE_KEEPER


class UserCreate(UserBase):
    """POST /users — Admin only."""
    password : str = Field(..., min_length=8, description="Plain-text; will be hashed before storage.")


class UserUpdate(BaseModel):
    """PATCH /users/{id} — Admin only. All fields optional."""
    full_name : Optional[str]      = Field(None, min_length=2, max_length=120)
    email     : Optional[EmailStr] = None
    role      : Optional[UserRole] = None
    is_active : Optional[bool]     = None


class UserResponse(UserBase):
    """GET /users or embedded in TokenResponse."""
    id            : str
    is_active     : bool
    created_at    : datetime
    last_login_at : Optional[datetime] = None

    model_config = {"from_attributes": True}


# ══════════════════════════════════════════════════════════════════════════════
# ███  EMPLOYEE SCHEMAS
# ══════════════════════════════════════════════════════════════════════════════

class EmployeeBase(BaseModel):
    """
    Core employee fields shared by Create and Response schemas.

    Employees are technicians and field staff — they do not log into the WMS.
    They are selected from a dropdown by the Store Keeper when issuing items.
    """
    full_name               : str              = Field(..., min_length=2, max_length=120,
                                                       examples=["Ali Hassan Juma"])
    gender                  : Gender           = Gender.UNSPECIFIED
    date_of_birth           : Optional[date]   = None
    national_id             : Optional[str]    = Field(
                                                    None, max_length=50,
                                                    description="Tanzania NIDA national ID number"
                                                 )
    zanzibar_id             : Optional[str]    = Field(
                                                    None, max_length=50,
                                                    description="Zanzibar resident ID e.g. ZNZ-12345678"
                                                 )
    phone                   : Optional[str]    = Field(None, max_length=30,
                                                       examples=["+255 777 123 456"])
    email                   : Optional[EmailStr] = None
    address                 : Optional[str]    = None
    emergency_contact_name  : Optional[str]    = Field(None, max_length=120)
    emergency_contact_phone : Optional[str]    = Field(None, max_length=30)
    department              : Optional[str]    = Field(
                                                    None, max_length=100,
                                                    examples=["Electrical", "Network",
                                                              "Civil Engineering", "ICT"]
                                                 )
    job_title               : Optional[str]    = Field(
                                                    None, max_length=100,
                                                    examples=["Senior Technician",
                                                              "Field Engineer", "Electrician"]
                                                 )
    employment_status       : EmploymentStatus = EmploymentStatus.ACTIVE
    date_joined             : Optional[date]   = None
    date_left               : Optional[date]   = None
    certifications          : Optional[str]    = Field(
                                                    None,
                                                    description=(
                                                        "Comma-separated qualifications — "
                                                        "e.g. 'IEE Wiring Regs, OSHA Safety, Fiber Splicing'"
                                                    )
                                                 )
    notes                   : Optional[str]    = None
    photo_url               : Optional[str]    = Field(None, max_length=500,
                                                       description="Relative path or URL to profile photo")


class EmployeeCreate(EmployeeBase):
    """
    POST /employees — Admin or Store Keeper.
    Leave employee_no blank to auto-generate (EMP-001, EMP-002 …).
    """
    employee_no : Optional[str] = Field(
        None, max_length=20,
        description="Leave blank to auto-generate e.g. EMP-001"
    )

    @field_validator("date_left")
    @classmethod
    def date_left_requires_terminated_or_leave(cls, v, info):
        """date_left only makes sense when the employee is leaving or on leave."""
        if v and info.data.get("employment_status") not in (
            EmploymentStatus.TERMINATED,
            EmploymentStatus.ON_LEAVE,
        ):
            raise ValueError(
                "date_left should only be set when employment_status "
                "is TERMINATED or ON_LEAVE."
            )
        return v


class EmployeeUpdate(BaseModel):
    """PATCH /employees/{id} — all fields optional for partial updates."""
    full_name               : Optional[str]              = None
    gender                  : Optional[Gender]           = None
    date_of_birth           : Optional[date]             = None
    national_id             : Optional[str]              = None
    zanzibar_id             : Optional[str]              = None
    phone                   : Optional[str]              = None
    email                   : Optional[EmailStr]         = None
    address                 : Optional[str]              = None
    emergency_contact_name  : Optional[str]              = None
    emergency_contact_phone : Optional[str]              = None
    department              : Optional[str]              = None
    job_title               : Optional[str]              = None
    employment_status       : Optional[EmploymentStatus] = None
    date_joined             : Optional[date]             = None
    date_left               : Optional[date]             = None
    certifications          : Optional[str]              = None
    notes                   : Optional[str]              = None
    photo_url               : Optional[str]              = None


class EmployeeResponse(EmployeeBase):
    """GET /employees or /employees/{id}"""
    id          : str
    employee_no : str
    created_at  : datetime
    updated_at  : Optional[datetime] = None

    model_config = {"from_attributes": True}


class EmployeeSummary(BaseModel):
    """
    Compact employee view — used in:
      - Stock Out dropdowns (Store Keeper selecting who receives items)
      - Transaction response payloads (showing who received each item)
    """
    id                : str
    employee_no       : str
    full_name         : str
    department        : Optional[str]
    job_title         : Optional[str]
    employment_status : EmploymentStatus

    model_config = {"from_attributes": True}


class EmployeeItemHistory(BaseModel):
    """
    GET /employees/{id}/history

    All stock-out transactions for a specific employee.
    Also used when scanning a barcode — returns the employee who last received
    that item along with the full issuance history.
    """
    employee           : EmployeeSummary
    total_items_issued : int
    transactions       : List["StockTransactionResponse"]


# ══════════════════════════════════════════════════════════════════════════════
# ███  WAREHOUSE SCHEMAS
# ══════════════════════════════════════════════════════════════════════════════

class WarehouseBase(BaseModel):
    name        : str            = Field(..., min_length=2, max_length=120,
                                         examples=["Main Warehouse"])
    location    : Optional[str]  = Field(None, max_length=255)
    description : Optional[str]  = None


class WarehouseCreate(WarehouseBase):
    """POST /warehouses — Admin only."""
    pass


class WarehouseUpdate(BaseModel):
    """PATCH /warehouses/{id}"""
    name        : Optional[str]  = Field(None, min_length=2, max_length=120)
    location    : Optional[str]  = None
    description : Optional[str]  = None
    is_active   : Optional[bool] = None


class WarehouseResponse(WarehouseBase):
    """GET /warehouses"""
    id         : str
    is_active  : bool
    created_at : datetime

    model_config = {"from_attributes": True}


# ══════════════════════════════════════════════════════════════════════════════
# ███  SUPPLIER SCHEMAS
# ══════════════════════════════════════════════════════════════════════════════

class SupplierBase(BaseModel):
    name         : str             = Field(..., min_length=2, max_length=200,
                                           examples=["Zanzibar Tech Supplies"])
    contact_name : Optional[str]   = None
    email        : Optional[EmailStr] = None
    phone        : Optional[str]   = Field(None, max_length=30)
    address      : Optional[str]   = None


class SupplierCreate(SupplierBase):
    """POST /suppliers"""
    pass


class SupplierUpdate(BaseModel):
    """PATCH /suppliers/{id}"""
    name         : Optional[str]      = None
    contact_name : Optional[str]      = None
    email        : Optional[EmailStr] = None
    phone        : Optional[str]      = None
    address      : Optional[str]      = None
    is_active    : Optional[bool]     = None


class SupplierResponse(SupplierBase):
    """GET /suppliers"""
    id         : str
    is_active  : bool
    created_at : datetime

    model_config = {"from_attributes": True}


# ══════════════════════════════════════════════════════════════════════════════
# ███  ITEM SCHEMAS
# ══════════════════════════════════════════════════════════════════════════════

class ItemBase(BaseModel):
    item_name           : str            = Field(..., min_length=2, max_length=200,
                                                 examples=["Network Cable CAT6"])
    description         : Optional[str]  = None
    category            : ItemCategory
    unit                : StockUnit      = StockUnit.PIECES
    barcode             : Optional[str]  = Field(None, max_length=100)
    minimum_stock_level : int            = Field(0, ge=0,
                                                  description="Triggers low-stock alert when quantity falls below this")
    warehouse_id        : str
    shelf               : Optional[str]  = Field(None, max_length=50, examples=["B2"])
    rack                : Optional[str]  = Field(None, max_length=50, examples=["Rack B2-4"])
    bin_location        : Optional[str]  = Field(None, max_length=50, examples=["BIN: RACK B2-4"])
    purchase_request_no : Optional[str]  = Field(None, max_length=50, examples=["4287"])
    purchase_order_no   : Optional[str]  = Field(None, max_length=50, examples=["1000"])
    asset_id            : Optional[str]  = Field(None, max_length=50, examples=["104.0234"])
    supplier_id         : Optional[str]  = None
    unit_cost           : Optional[Decimal] = Field(None, ge=0)


class ItemCreate(ItemBase):
    """POST /items — Store Keeper or Admin."""
    item_code : Optional[str] = Field(
        None, max_length=30,
        description="Leave blank to auto-generate e.g. ITM-00345"
    )


class ItemUpdate(BaseModel):
    """PATCH /items/{id}"""
    item_name           : Optional[str]          = None
    description         : Optional[str]          = None
    category            : Optional[ItemCategory] = None
    unit                : Optional[StockUnit]    = None
    barcode             : Optional[str]          = None
    minimum_stock_level : Optional[int]          = Field(None, ge=0)
    warehouse_id        : Optional[str]          = None
    shelf               : Optional[str]          = None
    rack                : Optional[str]          = None
    bin_location        : Optional[str]          = None
    purchase_request_no : Optional[str]          = None
    purchase_order_no   : Optional[str]          = None
    asset_id            : Optional[str]          = None
    supplier_id         : Optional[str]          = None
    unit_cost           : Optional[Decimal]      = None
    is_active           : Optional[bool]         = None


class ItemResponse(ItemBase):
    """GET /items"""
    id         : str
    item_code  : str
    quantity   : int
    is_active  : bool
    created_at : datetime
    updated_at : Optional[datetime] = None

    model_config = {"from_attributes": True}


class ItemLabelSchema(BaseModel):
    """
    Payload used by the label / barcode sticker printing endpoint (§4.6).

    Each printed sticker contains:
      - Item Name & Item Code
      - Scannable barcode
      - Warehouse bin location
      - Purchase Request and Purchase Order numbers
      - Asset ID
    """
    item_name           : str
    item_code           : str
    barcode             : Optional[str]
    bin_location        : Optional[str]
    purchase_request_no : Optional[str]
    purchase_order_no   : Optional[str]
    asset_id            : Optional[str]

    model_config = {"from_attributes": True}


# ══════════════════════════════════════════════════════════════════════════════
# ███  STOCK TRANSACTION SCHEMAS
# ══════════════════════════════════════════════════════════════════════════════

class StockInCreate(BaseModel):
    """
    POST /transactions/stock-in

    Records items received from a supplier (§4.2).
    The system automatically adds `quantity` to item.quantity and writes
    a transaction entry to the inventory log.
    """
    item_id                  : str
    quantity                 : int      = Field(..., gt=0, description="Must be greater than 0")
    warehouse_id             : str
    supplier_id              : Optional[str] = None
    reference_number         : Optional[str] = Field(
                                                  None, max_length=80,
                                                  description="Invoice or delivery note number"
                                               )
    invoice_or_delivery_note : Optional[str] = Field(
                                                  None, max_length=255,
                                                  description="File path or URL of uploaded delivery note"
                                               )
    transaction_date         : datetime = Field(default_factory=datetime.utcnow)
    notes                    : Optional[str] = None


class StockOutCreate(BaseModel):
    """
    POST /transactions/stock-out

    Records items issued to an employee / project (§4.3).
    The system automatically deducts `quantity` from item.quantity.

    The Store Keeper selects the employee from a dropdown — employee.full_name
    and employee.department are auto-populated into the transaction record.

    Only MECCO employees registered in the Employee table may receive items.
    SUSPENDED / TERMINATED employees are rejected by the API validation layer.
    """
    item_id          : str
    quantity         : int      = Field(..., gt=0)
    warehouse_id     : str
    employee_id      : str      = Field(..., description="Select from employees dropdown — FK to employees.id")
    project_name     : Optional[str] = Field(None, max_length=200)
    reference_number : Optional[str] = Field(None, max_length=80)
    transaction_date : datetime = Field(default_factory=datetime.utcnow)
    notes            : Optional[str] = None


class TransferCreate(BaseModel):
    """
    POST /transactions/transfer

    Moves stock from one warehouse to another (§4.7).
    Recorded as a single TRANSFER transaction; both source and destination
    warehouse IDs are stored. Item.quantity does not change — only location.
    """
    item_id               : str
    quantity              : int = Field(..., gt=0)
    from_warehouse_id     : str
    to_warehouse_id       : str
    reference_number      : Optional[str] = None
    transaction_date      : datetime      = Field(default_factory=datetime.utcnow)
    notes                 : Optional[str] = None

    @model_validator(mode="after")
    def warehouses_must_differ(self) -> "TransferCreate":
        if self.from_warehouse_id == self.to_warehouse_id:
            raise ValueError("Source and destination warehouse must be different.")
        return self


class AdjustmentCreate(BaseModel):
    """
    POST /transactions/adjust

    Manual stock correction — Admin only.
    Used after a physical stock-take when the system quantity does not match
    the actual count. A reason note is required for audit purposes.
    """
    item_id          : str
    new_quantity     : int = Field(..., ge=0, description="The correct stock count after physical stock-take")
    warehouse_id     : str
    reference_number : Optional[str] = None
    notes            : str = Field(..., min_length=5,
                                   description="Reason for adjustment — required for audit trail")


class StockTransactionResponse(BaseModel):
    """GET /transactions or embedded in other responses."""
    id               : str
    transaction_type : TransactionType
    transaction_date : datetime
    reference_number : Optional[str]
    item_id          : str
    quantity         : int
    balance_after    : int
    warehouse_id     : str
    supplier_id      : Optional[str]
    employee_id      : Optional[str]
    issued_to_name   : Optional[str]
    department       : Optional[str]
    project_name     : Optional[str]
    notes            : Optional[str]
    processed_by_id  : str

    model_config = {"from_attributes": True}


class InventoryLedgerRow(BaseModel):
    """
    Single row in the inventory ledger table view (§4.4).

    Maps to the table format shown in the proposal:
      Date | Item | Qty In | Qty Out | Balance | By
    """
    date             : datetime
    item_name        : str
    item_code        : str
    qty_in           : Optional[int] = None   # Set for STOCK_IN / RETURN
    qty_out          : Optional[int] = None   # Set for STOCK_OUT / TRANSFER
    balance          : int
    transaction_type : TransactionType
    processed_by     : str


# ══════════════════════════════════════════════════════════════════════════════
# ███  ALERT SCHEMAS
# ══════════════════════════════════════════════════════════════════════════════

class AlertResponse(BaseModel):
    """GET /alerts"""
    id          : str
    alert_type  : AlertType
    item_id     : str
    message     : str
    threshold   : Optional[int]
    current_qty : int
    status      : AlertStatus
    created_at  : datetime
    resolved_at : Optional[datetime] = None

    model_config = {"from_attributes": True}


# Response for barcode scan lookup used by managers
class BarcodeScanResponse(BaseModel):
    item              : ItemResponse
    last_holder       : Optional[EmployeeSummary] = None
    recent_transactions : List[StockTransactionResponse] = []

    model_config = {"from_attributes": True}


class AlertUpdateStatus(BaseModel):
    """PATCH /alerts/{id} — resolve or dismiss an alert."""
    status : AlertStatus = Field(..., description="New status: resolved or dismissed")


# ──────────────────────────────────────────────────────────────────────────────
# EMAIL ALERT SETTINGS SCHEMAS
# ──────────────────────────────────────────────────────────────────────────────
class EmailAlertSettingBase(BaseModel):
    enabled      : bool = True
    warehouse_id : Optional[str] = None
    category     : Optional[ItemCategory] = None
    recipients   : Optional[str] = None  # comma-separated emails


class EmailAlertSettingCreate(EmailAlertSettingBase):
    pass


class EmailAlertSettingUpdate(BaseModel):
    enabled      : Optional[bool] = None
    warehouse_id : Optional[str] = None
    category     : Optional[ItemCategory] = None
    recipients   : Optional[str] = None


class EmailAlertSettingResponse(EmailAlertSettingBase):
    id         : str
    created_at : datetime
    updated_at : Optional[datetime] = None

    model_config = {"from_attributes": True}


# ══════════════════════════════════════════════════════════════════════════════
# ███  AUDIT LOG SCHEMAS
# ══════════════════════════════════════════════════════════════════════════════

class AuditLogResponse(BaseModel):
    """GET /audit-logs — Admin only."""
    id            : str
    timestamp     : datetime
    user_id       : Optional[str]
    action        : AuditAction
    resource_type : str
    resource_id   : Optional[str]
    description   : str
    ip_address    : Optional[str]

    model_config = {"from_attributes": True}


# ══════════════════════════════════════════════════════════════════════════════
# ███  REPORT SCHEMAS  (§4.8)
# ══════════════════════════════════════════════════════════════════════════════

class DailyStockReportRow(BaseModel):
    """
    GET /reports/daily?date=2026-03-13

    All stock movements (in and out) for a selected day.
    Exported to Excel.
    """
    date            : date
    item_code       : str
    item_name       : str
    category        : ItemCategory
    warehouse       : str
    qty_in          : int = 0
    qty_out         : int = 0
    closing_balance : int
    processed_by    : str


class MonthlyUsageReportRow(BaseModel):
    """
    GET /reports/monthly?month=2026-02

    Summary of items consumed per month — broken down by project or department.
    Exported to Excel.
    """
    month        : str            # e.g. "February 2026"
    item_code    : str
    item_name    : str
    department   : Optional[str]
    project_name : Optional[str]
    total_issued : int
    unit         : StockUnit


class LowStockReportRow(BaseModel):
    """
    GET /reports/low-stock

    All items currently below their minimum stock level.
    Exported to Excel. Also visible on the dashboard.
    """
    item_code           : str
    item_name           : str
    category            : ItemCategory
    warehouse           : str
    current_qty         : int
    minimum_stock_level : int
    deficit             : int     # minimum_stock_level - current_qty


class SupplierReportRow(BaseModel):
    """
    GET /reports/suppliers

    History of items received from each supplier.
    Exported to Excel.
    """
    supplier_name    : str
    item_code        : str
    item_name        : str
    total_received   : int
    last_received_at : datetime


class ItemMovementReportRow(BaseModel):
    """
    GET /reports/items/{item_id}/movement

    Complete transaction history for a specific item — the full ledger.
    Exported to Excel.
    """
    date             : datetime
    transaction_type : TransactionType
    quantity         : int
    balance_after    : int
    reference_number : Optional[str]
    issued_to_name   : Optional[str]
    project_name     : Optional[str]
    warehouse        : str
    processed_by     : str


# ══════════════════════════════════════════════════════════════════════════════
# ███  DASHBOARD SCHEMAS  (§4.9)
# ══════════════════════════════════════════════════════════════════════════════

class StockByCategory(BaseModel):
    """KPI card — total stock per item category."""
    category    : ItemCategory
    total_items : int
    total_qty   : int


class StockByWarehouse(BaseModel):
    """KPI card — total stock per warehouse."""
    warehouse   : str
    total_items : int
    total_qty   : int


class TopUsedItem(BaseModel):
    """Entry in the Top 10 most frequently issued items chart."""
    item_code    : str
    item_name    : str
    total_issued : int
    unit         : StockUnit


class DashboardSummary(BaseModel):
    """
    GET /dashboard

    Complete payload for the Manager / Admin dashboard (§4.9).
    Includes KPI counts, category breakdown, warehouse breakdown,
    top used items, and recent transactions.
    """
    total_items_count         : int
    total_low_stock_alerts    : int
    total_out_of_stock_alerts : int
    stock_by_category         : List[StockByCategory]
    stock_by_warehouse        : List[StockByWarehouse]
    top_used_items            : List[TopUsedItem]
    recent_transactions       : List[StockTransactionResponse]


# ──────────────────────────────────────────────────────────────────────────────
# Resolve forward references for circular schemas
# ──────────────────────────────────────────────────────────────────────────────
# EmployeeItemHistory references StockTransactionResponse which is defined later
# in the same file — call model_rebuild() to resolve the forward ref.
EmployeeItemHistory.model_rebuild()
TokenResponse.model_rebuild()
from fastapi.testclient import TestClient
from types import SimpleNamespace

import crud
from main import app
from settings import settings
import utils.barcode as barcode_utils
import routers.deps as deps
from types import SimpleNamespace
import models


client = TestClient(app)


def test_get_item_barcode_returns_png(monkeypatch):
    # Prepare fake item object
    fake_item = SimpleNamespace(
        id="itm-1",
        item_code="ITM-00001",
        barcode=None,
        item_name="Test Item",
        warehouse_id="wh-1",
    )

    # Monkeypatch crud.item.get to return our fake item regardless of db
    monkeypatch.setattr(crud.item, "get", lambda db, item_id: fake_item)
    # Monkeypatch authentication dependency to return a manager user
    monkeypatch.setattr(deps, "get_current_user", lambda: SimpleNamespace(role=models.UserRole.MANAGER))

    # Monkeypatch barcode generator to avoid external dependency
    monkeypatch.setattr(barcode_utils, "generate_barcode_image", lambda value, barcode_format, dpi: b"PNGDATA")

    # Set a prefix
    monkeypatch.setattr(settings, "BARCODE_PREFIX", "BC-")

    resp = client.get(f"/items/{fake_item.id}/barcode")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("image/png")
    assert resp.content == b"PNGDATA"


def test_scan_barcode_manager_returns_item_and_transactions(monkeypatch):
    fake_item = SimpleNamespace(
        id="itm-2",
        item_code="ITM-00002",
        barcode="BC-ITM-00002",
        item_name="Device 2",
        warehouse_id="wh-1",
    )

    fake_employee = SimpleNamespace(
        id="emp-1",
        employee_no="EMP-001",
        full_name="Ali",
        department="Electrical",
        employment_status=None,
    )

    # Fake transaction objects
    class FakeTx:
        def __init__(self):
            self.id = "tx-1"
            self.transaction_type = None
            self.transaction_date = None
            self.reference_number = None
            self.item_id = fake_item.id
            self.quantity = 1
            self.balance_after = 9
            self.warehouse_id = fake_item.warehouse_id
            self.supplier_id = None
            self.employee_id = None
            self.issued_to_name = None
            self.department = None
            self.project_name = None
            self.notes = None
            self.processed_by_id = "user-1"
            self.item = fake_item
            self.warehouse = SimpleNamespace(name="Main Warehouse")
            self.processed_by_user = SimpleNamespace(full_name="StoreKeeper")

    fake_tx = FakeTx()

    monkeypatch.setattr(crud.item, "get_by_barcode", lambda db, barcode: fake_item)
    monkeypatch.setattr(crud.item, "get_last_issued_employee", lambda db, item_id: fake_employee)
    monkeypatch.setattr(crud.transaction, "list", lambda db, item_id, limit=10: [fake_tx])
    monkeypatch.setattr(deps, "get_current_user", lambda: SimpleNamespace(role=models.UserRole.MANAGER))

    resp = client.get(f"/items/scan/{fake_item.barcode}")
    assert resp.status_code == 200
    data = resp.json()
    assert data["item"]["item_code"] == fake_item.item_code
    assert data["last_holder"]["full_name"] == fake_employee.full_name
    assert isinstance(data["recent_transactions"], list)
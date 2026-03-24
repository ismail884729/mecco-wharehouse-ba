from pydantic_settings import BaseSettings
from pydantic import AnyHttpUrl
from typing import List, Optional


class Settings(BaseSettings):
    # Database connection URL (can be overridden via .env with DATABASE_URL)
    DATABASE_URL: str = "sqlite:///./mecco_wms.db"

   

    # Email / SMTP settings
    SEND_ALERT_EMAILS: bool = False
    SMTP_HOST: Optional[str] = None
    SMTP_PORT: int = 587
    SMTP_USER: Optional[str] = None
    SMTP_PASS: Optional[str] = None
    ALERTS_FROM_EMAIL: Optional[str] = None

    # Uploads
    UPLOADS_DIR: str = "./uploads"
    UPLOADS_INVOICES_SUBDIR: str = "invoices"
    MAX_UPLOAD_SIZE_BYTES: int = 5 * 1024 * 1024  # 5 MB default
    ALLOWED_UPLOAD_CONTENT_TYPES: List[str] = [
        "application/pdf",
        "image/png",
        "image/jpeg",
        "image/jpg",
    ]

    # Barcode generation
    BARCODE_PREFIX: str = ""  # e.g. "BC-" to prefix item_code
    BARCODE_FORMAT: str = "code128"  # code128, ean13, etc. (depends on python-barcode support)
    BARCODE_DPI: int = 300

    class Config:
        env_file = ".env"


settings = Settings()

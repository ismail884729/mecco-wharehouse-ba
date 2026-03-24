from io import BytesIO
from typing import Optional


def generate_barcode_image(value: str, barcode_format: str = "code128", dpi: int = 300) -> bytes:
    """
    Generate a barcode image (PNG) for the provided value using python-barcode
    with ImageWriter. Returns raw PNG bytes.

    Raises ImportError if required libraries are not installed.
    """
    try:
        # python-barcode (package name: python-barcode) and Pillow are required
        import barcode
        from barcode.writer import ImageWriter
    except Exception as e:
        raise ImportError(
            "Barcode generation requires 'python-barcode' and 'Pillow'. "
            "Install with: pip install python-barcode pillow"
        ) from e

    # Get barcode class for the requested format
    try:
        BarcodeClass = barcode.get_barcode_class(barcode_format)
    except Exception:
        # fallback to code128 if unknown
        BarcodeClass = barcode.get_barcode_class("code128")

    writer = ImageWriter()
    # Configure writer options
    options = {
        "dpi": dpi,
        "module_width": 0.2,
        "module_height": 15.0,
        "quiet_zone": 6.5,
    }

    code = BarcodeClass(value, writer=writer)
    buf = BytesIO()
    code.write(buf, options=options)
    buf.seek(0)
    return buf.read()

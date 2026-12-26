# SGQR Generator: Singapore Bank Friendly

A Python package for parsing, modifying, and generating SGQR (Singapore Quick Response) codes.

SGQR is a unified payment QR code standard used in Singapore. It wraps various payment schemes (e.g. PayNow, NETS, GrabPay) using a Tag-Length-Value (TLV) encoding format. This library allows you to easily load an SGQR payload, update its fields (like transaction amount or payment reference), and generate a new, valid SGQR payload with a recomputed CRC16 checksum.

## Installation

Install the package via `pip` or your favorite package manager:

```bash
pip install sgqrgen
```

Or with `uv`:

```bash
uv add sgqrgen
```

## Quick Start

1. Using a Singapore Bank App (e.g. UOB TMRW), generate a MyQR code for payment
   1. For example, using UOB TMRW on the iPhone (updated as of 2026-06-15).
   1. Open and login to UOB TMRW app.
   1. Tap `Scan to pay`.
   1. On top top menu bar, choose `MR QR`.
   1. Scan the QR code generated using any QR Reader.
   1. Get the string `sgqr_str = "00020101021125280009SG.PAYNOW010100211+659876543203011530370254040.005802SG5913TAN AH GAO 63042968"`

1. Create an instance of the `SgQRGenerator` class with the initial string, then modify it and export:

   ```python
   from decimal import Decimal
   from sgqrgen import SgQRGenerator

   # Initial SGQR string (e.g. PayNow merchant QR code)
   sgqr_str = "00020101021125280009SG.PAYNOW010100211+659876543203011530370254040.005802SG5913TAN AH GAO 63042968"

   # Initialize generator (amount and comments are locked by default)
   qr_gen = SgQRGenerator(sgqr_str)

   # Set amount to $8.00 and the payment comment/reference
   qr_gen.change_price(Decimal("8.00")).change_comments("shop-sku-001")

   # Export the QR code image (format is inferred from the file extension)
   qr_gen.output_qrcode("output-qrcode.png")
   qr_gen.output_qrcode("output-qrcode.svg", scale=10, border=2)
   qr_gen.output_qrcode("output-qrcode.pdf", scale=50, border=4)

   # Get the updated raw SGQR string payload
   print("Updated payload:", qr_gen.qr)
   ```

   See [example-default.py](example-default.py) for a version that reads the SGQR string from a `.env` file (`SGQR_STR=...`) using `python-dotenv`.

## API

### `SgQRGenerator(initial_sgqr_str, lock_comments=True, lock_amount=True, expiry_date=None)`

| Parameter | Description |
| --- | --- |
| `initial_sgqr_str` | Existing SGQR payload. Must not be empty. The CRC is recomputed. |
| `lock_comments` | `True` marks the QR as dynamic (Tag 01 = `12`) so banking apps treat the reference as read-only; `False` marks it static (`11`). |
| `lock_amount` | `True` sets the PayNow "amount editable" flag (sub-tag 03 of the `SG.PAYNOW` template) to `0` (locked); `False` sets it to `1` (editable). |
| `expiry_date` | Optional PayNow expiry date (sub-tag `04`) in `YYYYMMDD` format. When `None` (default), sub-tag `04` is omitted entirely so the QR does not expire per the PayNow spec. Any invalid non-`YYYYMMDD` sub-tag `04` value in `initial_sgqr_str` (such as `"31129999"`) is stripped with a warning. |

> [!NOTE]
> The amount lock is an explicit flag in the PayNow spec. There is no dedicated "lock reference" flag, so `lock_comments` relies on the dynamic-QR marker; how the reference is displayed is up to each banking app. `lock_amount` only takes effect if the payload contains a PayNow template.

### Methods

All `change_*` methods return the generator, so calls can be chained. `qr` always holds the current valid payload.

- `change_price(amount: Decimal)` - sets the amount (Tag 54).
  - Raises `TypeError` if `amount` is not a `Decimal`.
  - Raises `ValueError` if it does not have exactly 2 decimal places, or is zero or negative.
- `change_comments(msg: str = "")` - sets the payment reference (Tag 62, sub-tag 01). An empty string removes it.
  - Raises `ValueError` if `msg` is longer than 25 characters or contains characters other than ASCII letters, digits, space, `_` and `-`.
- `change_expiry(expiry_date: str | None = None)` - sets the PayNow expiry date (sub-tag `04`) in `YYYYMMDD` format, or omits sub-tag `04` when `None` so the QR does not expire.
  - Raises `TypeError` if `expiry_date` is not a `str` or `None`.
  - Raises `ValueError` if `expiry_date` is not a valid 8-digit ASCII `YYYYMMDD` calendar date.
- `change_merchant_name(name: str)` - sets the merchant name (Tag `59`).
  - Raises `TypeError` if `name` is not a `str`.
  - Raises `ValueError` if `name` is empty/whitespace-only, longer than 25 characters, or contains non-printable/non-ASCII characters.
- `output_qrcode(outname="output-qrcode.png", scale=20, border=2)` - saves the QR code image using `segno`. Progress is reported via `logging` (logger `sgqrgen.sgqrgen`, level `INFO`), not `print`.
- `SgQRGenerator.parse_sgqr(str)`, `SgQRGenerator.build_sgqr(dict)`, `SgQRGenerator.crc16(bytes)` - static helpers for TLV parsing, payload building (with CRC) and checksum.

### Decoders

All decoder methods return `None` when the underlying tag or sub-tag is absent:

- `decode_proxy_type()` - PayNow proxy type (Merchant Account Information Tags `26`–`51`, sub-tag `01`). Maps `"0"` → `"Mobile"`, `"2"` → `"UEN"`, `"3"` → `"VPA"`, or returns the raw code if unrecognized.
- `decode_proxy_value()` *(alias: `decode_uen`)* - PayNow proxy value (sub-tag `02`), prefixed with its type via `decode_proxy_type()` (e.g. `"UEN: 212312312AXXX"`, `"Mobile: +6598765432"`). Returns the raw sub-tag `02` value if sub-tag `01` is absent.
- `decode_currency()` - ISO 4217 alphabetic currency code from Tag `53` (e.g. `"702"` → `"SGD"`), or `None` if missing or unrecognized.
- `decode_amount()` - transaction amount from Tag `54`, prefixed with `decode_currency()` (e.g. `"SGD 0.01"`). Falls back to the raw amount (e.g. `"0.01"`) if the currency cannot be resolved. Reflects updates made via `change_price()`.
- `decode_merchant_name()` - merchant name from Tag `59` (typically truncated to 24 characters).
- `decode_expiry()` - PayNow expiry date from sub-tag `04` in `YYYYMMDD` format, or `None` if absent. Reflects updates made via `change_expiry()`.
- `decode_payment_reference()` - bill / payment reference from Tag `62`, sub-tag `01`. Reflects updates made via `change_comments()`.

```python
from sgqrgen import SgQRGenerator

sgqr_str = "00020101021226400009SG.PAYNOW010120213212312312AXXX0301052040000530370254040.015802SG5924HUAT HUAT MONEY COME COM6009Singapore62080104Test630450A4"
qr_gen = SgQRGenerator(sgqr_str)

print(qr_gen.decode_proxy_type())         # "UEN"
print(qr_gen.decode_proxy_value())        # "UEN: 212312312AXXX"
print(qr_gen.decode_currency())           # "SGD"
print(qr_gen.decode_amount())             # "SGD 0.01"
print(qr_gen.decode_merchant_name())      # "HUAT HUAT MONEY COME COM"
print(qr_gen.decode_payment_reference())  # "Test"
```

## Features

- **TLV Parsing**: Decodes standard Tag-Length-Value SGQR payloads, including nested templates.
- **Field Decoding**: Inspect PayNow proxy type/value (UEN or mobile), currency, formatted amount, merchant name, and payment reference directly from any SGQR payload.
- **Price Modification**: Update the transaction amount (Tag 54) with strict validation (`Decimal`, 2 d.p., greater than zero).
- **Comment/Reference Update**: Add or update the payment reference (Tag 62 / Sub-tag 01), validated for length and characters.
- **Locking**: Prevent payers from editing the amount (`lock_amount`) and reference (`lock_comments`).
- **CRC16 Recalculation**: The checksum (Tag 63) is recomputed on every change.
- **QR Image Generation**: Uses `segno` to export PNG, SVG, PDF and other formats at configurable scale and border.

## Requirements

- Python 3.10 or newer

## Development

```bash
uv sync
uv run pytest
```

## License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.

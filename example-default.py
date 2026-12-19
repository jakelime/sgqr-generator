import os
from decimal import Decimal

from dotenv import load_dotenv

from sgqrgen import SgQRGenerator

load_dotenv()


DEFAILT_SGQR_STR = "00020101021125280009SG.PAYNOW010100211+659876543203011530370254040.005802SG5913TAN AH GAO 63042968"
# Initial SGQR string (e.g. PayNow merchant QR code)
sgqr_str = os.getenv("SGQR_STR", DEFAILT_SGQR_STR)

# Initialize generator
qr_gen = SgQRGenerator(sgqr_str)

# Modify amount to $8.00 and set comment/reference to "membership"
qr_gen.change_price(Decimal("8.00")).change_comments("shop-sku-001-202069888")

# Export updated QR code image
qr_gen.output_qrcode("output-qrcode.png")
qr_gen.output_qrcode("output-qrcode.svg", scale=10, border=2)
qr_gen.output_qrcode("output-qrcode.pdf", scale=50, border=4)

# Get updated raw SGQR string payload
print("Updated payload:", qr_gen.qr)

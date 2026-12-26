import pytest
from decimal import Decimal
from sgqrgen import SgQRGenerator


@pytest.fixture
def qr_gen():
    sgqr_test_str = "00020101021125280009SG.PAYNOW010100211+659876543203011530370254040.005802SG5913TAN AH GAO 63042968"
    return SgQRGenerator(sgqr_test_str)


def test_change_price_happy_path(qr_gen, tmp_path):
    qr_gen.change_price(Decimal("8.00")).change_comments("membership")
    out_file = tmp_path / "output-qrcode.png"
    qr_gen.output_qrcode(str(out_file))
    assert out_file.exists()


@pytest.mark.parametrize("invalid_amount", ["8.00", 8.00])
def test_change_price_type_error(qr_gen, invalid_amount):
    with pytest.raises(TypeError, match="amount must be a Decimal instance"):
        qr_gen.change_price(invalid_amount)


@pytest.mark.parametrize("invalid_decimal", [
    Decimal("8"),
    Decimal("8.0"),
    Decimal("8.000")
])
def test_change_price_value_error(qr_gen, invalid_decimal):
    with pytest.raises(ValueError, match="amount must have exactly 2 decimal places"):
        qr_gen.change_price(invalid_decimal)


@pytest.mark.parametrize("non_positive", [Decimal("0.00"), Decimal("-0.01"), Decimal("-8.00")])
def test_change_price_non_positive(qr_gen, non_positive):
    with pytest.raises(ValueError, match="amount must be greater than zero"):
        qr_gen.change_price(non_positive)


VALID_PAYNOW_SGQR = (
    "000201"
    "010211"
    "26380009SG.PAYNOW010100211+659876543203011"
    "52040000"
    "5303702"
    "54040.00"
    "5802SG"
    "5910TAN AH GAO"
    "6009Singapore"
    "63040000"
)


@pytest.mark.parametrize(
    ("lock_comments", "lock_amount", "expected_tag_01", "expected_subtag_03"),
    [
        (True, True, "12", "0"),
        (True, False, "12", "1"),
        (False, True, "11", "0"),
        (False, False, "11", "1"),
    ],
)
def test_lock_configurations(
    lock_comments, lock_amount, expected_tag_01, expected_subtag_03
):
    gen = SgQRGenerator(
        VALID_PAYNOW_SGQR,
        lock_comments=lock_comments,
        lock_amount=lock_amount,
    )
    gen.change_price(Decimal("8.00")).change_comments("membership")

    parsed = SgQRGenerator.parse_sgqr(gen.qr)
    assert parsed["01"] == expected_tag_01
    assert parsed["54"] == "8.00"
    assert parsed["62"] == "0110membership"

    paynow_subtags = SgQRGenerator._parse_tlv(parsed["26"])
    assert paynow_subtags["00"] == "SG.PAYNOW"
    assert paynow_subtags["03"] == expected_subtag_03

    # Verify CRC16 checksum is valid
    expected_crc = f"{SgQRGenerator.crc16(gen.qr[:-4].encode('utf-8')):04X}"
    assert parsed["63"] == expected_crc


def test_default_locks_applied_immediately():
    gen = SgQRGenerator(VALID_PAYNOW_SGQR)
    parsed = SgQRGenerator.parse_sgqr(gen.qr)
    assert parsed["01"] == "12"
    paynow_subtags = SgQRGenerator._parse_tlv(parsed["26"])
    assert paynow_subtags["03"] == "0"


def test_lock_amount_finds_paynow_in_other_merchant_tag():
    sgqr = (
        "000201"
        "010211"
        "27380009SG.PAYNOW010100211+659876543203011"
        "5303702"
        "5802SG"
        "63040000"
    )
    gen = SgQRGenerator(sgqr, lock_amount=True)
    parsed = SgQRGenerator.parse_sgqr(gen.qr)
    paynow_subtags = SgQRGenerator._parse_tlv(parsed["27"])
    assert paynow_subtags["03"] == "0"


UEN_PAYNOW_SGQR = (
    "000201"
    "010212"
    "26400009SG.PAYNOW010120213202655343KHGS03010"
    "52040000"
    "5303702"
    "54040.01"
    "5802SG"
    "5924HIGHER GROUND SPORT CLIM"
    "6009Singapore"
    "62080104Test"
    "630450A4"
)


def test_decoders_uen_paynow():
    gen = SgQRGenerator(UEN_PAYNOW_SGQR)
    assert gen.decode_proxy_type() == "UEN"
    assert gen.decode_proxy_value() == "UEN: 202655343KHGS"
    assert gen.decode_uen() == "UEN: 202655343KHGS"
    assert gen.decode_currency() == "SGD"
    assert gen.decode_amount() == "SGD 0.01"
    assert gen.decode_merchant_name() == "HIGHER GROUND SPORT CLIM"
    assert gen.decode_payment_reference() == "Test"


def test_decoders_mobile_paynow_and_reference_updates():
    gen = SgQRGenerator(VALID_PAYNOW_SGQR)
    assert gen.decode_proxy_type() == "Mobile"
    assert gen.decode_proxy_value() == "Mobile: +6598765432"
    assert gen.decode_currency() == "SGD"
    assert gen.decode_amount() == "SGD 0.00"
    assert gen.decode_merchant_name() == "TAN AH GAO"
    assert gen.decode_payment_reference() is None

    gen.change_price(Decimal("8.00"))
    assert gen.decode_amount() == "SGD 8.00"

    gen.change_comments("membership")
    assert gen.decode_payment_reference() == "membership"

    gen.change_comments("")
    assert gen.decode_payment_reference() is None


def test_decoders_find_paynow_in_other_merchant_tag():
    sgqr = (
        "000201"
        "010211"
        "27380009SG.PAYNOW010100211+659876543203011"
        "5303702"
        "5802SG"
        "63040000"
    )
    gen = SgQRGenerator(sgqr)
    assert gen.decode_proxy_type() == "Mobile"
    assert gen.decode_proxy_value() == "Mobile: +6598765432"


def test_decoders_missing_fields_return_none():
    minimal_sgqr = "00020101021153037025802SG63040000"
    gen = SgQRGenerator(minimal_sgqr)
    assert gen.decode_proxy_type() is None
    assert gen.decode_proxy_value() is None
    assert gen.decode_uen() is None
    assert gen.decode_currency() == "SGD"
    assert gen.decode_amount() is None
    assert gen.decode_merchant_name() is None
    assert gen.decode_payment_reference() is None


def test_decode_proxy_type_unknown_code_returns_raw():
    sgqr = (
        "000201"
        "010211"
        "26380009SG.PAYNOW010190211+659876543203011"
        "5303702"
        "5802SG"
        "63040000"
    )
    gen = SgQRGenerator(sgqr)
    assert gen.decode_proxy_type() == "9"


def test_decode_proxy_value_without_proxy_type_returns_raw():
    sgqr = (
        "000201"
        "010211"
        "26330009SG.PAYNOW0211+659876543203011"
        "5303702"
        "5802SG"
        "63040000"
    )
    gen = SgQRGenerator(sgqr)
    assert gen.decode_proxy_type() is None
    assert gen.decode_proxy_value() == "+6598765432"


def test_decode_currency_and_amount_variants():
    usd_sgqr = "000201010211530384054040.015802SG63040000"
    gen_usd = SgQRGenerator(usd_sgqr)
    assert gen_usd.decode_currency() == "USD"
    assert gen_usd.decode_amount() == "USD 0.01"

    missing_currency_sgqr = "00020101021154040.015802SG63040000"
    gen_missing = SgQRGenerator(missing_currency_sgqr)
    assert gen_missing.decode_currency() is None
    assert gen_missing.decode_amount() == "0.01"

    unknown_currency_sgqr = "000201010211530399954040.015802SG63040000"
    gen_unknown = SgQRGenerator(unknown_currency_sgqr)
    assert gen_unknown.decode_currency() is None
    assert gen_unknown.decode_amount() == "0.01"

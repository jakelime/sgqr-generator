import logging
import pytest
from datetime import date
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


def _make_paynow_sgqr_with_expiry(expiry: str, tag: str = "26", merchant_name: str = "NA") -> str:
    paynow_inner = f"0009SG.PAYNOW010100211+65828878650301004{len(expiry):02d}{expiry}"
    return (
        "000201"
        "010212"
        f"{tag}{len(paynow_inner):02d}{paynow_inner}"
        "5303702"
        "54040.01"
        "5802SG"
        f"59{len(merchant_name):02d}{merchant_name}"
        "62210117testing-261226-17"
        "63040000"
    )


def _assert_valid_crc(qr: str) -> None:
    parsed = SgQRGenerator.parse_sgqr(qr)
    expected_crc = f"{SgQRGenerator.crc16(qr[:-4].encode('utf-8')):04X}"
    assert parsed["63"] == expected_crc


def test_init_omits_existing_valid_expiry_when_none(caplog):
    sgqr = _make_paynow_sgqr_with_expiry("20261231")
    with caplog.at_level(logging.WARNING, logger="sgqrgen.sgqrgen"):
        gen = SgQRGenerator(sgqr, expiry_date=None)

    assert caplog.records == []
    assert gen.expiry_date is None
    assert gen.decode_expiry() is None
    parsed = SgQRGenerator.parse_sgqr(gen.qr)
    paynow_subtags = SgQRGenerator._parse_tlv(parsed["26"])
    assert "04" not in paynow_subtags
    _assert_valid_crc(gen.qr)


@pytest.mark.parametrize("bad_existing", ["31129999", "20260230"])
def test_init_strips_invalid_expiry_and_warns(caplog, bad_existing):
    sgqr = _make_paynow_sgqr_with_expiry(bad_existing)
    with caplog.at_level(logging.WARNING, logger="sgqrgen.sgqrgen"):
        gen = SgQRGenerator(sgqr)

    assert any(
        rec.levelno == logging.WARNING and bad_existing in rec.message
        for rec in caplog.records
    )
    assert gen.expiry_date is None
    assert gen.decode_expiry() is None
    parsed = SgQRGenerator.parse_sgqr(gen.qr)
    paynow_subtags = SgQRGenerator._parse_tlv(parsed["26"])
    assert "04" not in paynow_subtags
    _assert_valid_crc(gen.qr)


def test_init_replaces_invalid_expiry_and_still_warns(caplog):
    sgqr = _make_paynow_sgqr_with_expiry("31129999")
    with caplog.at_level(logging.WARNING, logger="sgqrgen.sgqrgen"):
        gen = SgQRGenerator(sgqr, expiry_date="20261231")

    assert any(
        rec.levelno == logging.WARNING and "31129999" in rec.message
        for rec in caplog.records
    )
    assert gen.expiry_date == "20261231"
    assert gen.decode_expiry() == "20261231"
    parsed = SgQRGenerator.parse_sgqr(gen.qr)
    paynow_subtags = SgQRGenerator._parse_tlv(parsed["26"])
    assert paynow_subtags["04"] == "20261231"
    _assert_valid_crc(gen.qr)


@pytest.mark.parametrize("valid_expiry", ["20261231", "99991231", "20240229"])
def test_init_and_change_expiry_valid_dates(valid_expiry):
    gen = SgQRGenerator(VALID_PAYNOW_SGQR, expiry_date=valid_expiry)
    assert gen.expiry_date == valid_expiry
    assert gen.decode_expiry() == valid_expiry
    parsed = SgQRGenerator.parse_sgqr(gen.qr)
    assert SgQRGenerator._parse_tlv(parsed["26"])["04"] == valid_expiry
    _assert_valid_crc(gen.qr)

    # Chaining update
    returned = gen.change_expiry("20270115")
    assert returned is gen
    assert gen.expiry_date == "20270115"
    assert gen.decode_expiry() == "20270115"
    parsed = SgQRGenerator.parse_sgqr(gen.qr)
    assert SgQRGenerator._parse_tlv(parsed["26"])["04"] == "20270115"
    _assert_valid_crc(gen.qr)

    # Clearing via None and default arg
    gen.change_expiry(None)
    assert gen.expiry_date is None
    assert gen.decode_expiry() is None
    assert "04" not in SgQRGenerator._parse_tlv(SgQRGenerator.parse_sgqr(gen.qr)["26"])
    _assert_valid_crc(gen.qr)

    gen.change_expiry("20270115").change_expiry()
    assert gen.expiry_date is None
    assert gen.decode_expiry() is None
    assert "04" not in SgQRGenerator._parse_tlv(SgQRGenerator.parse_sgqr(gen.qr)["26"])
    _assert_valid_crc(gen.qr)


def test_expiry_with_tag_27_paynow_template():
    sgqr = _make_paynow_sgqr_with_expiry("20261231", tag="27")
    gen = SgQRGenerator(sgqr, expiry_date="20280501")
    assert gen.decode_expiry() == "20280501"
    parsed = SgQRGenerator.parse_sgqr(gen.qr)
    assert SgQRGenerator._parse_tlv(parsed["27"])["04"] == "20280501"
    _assert_valid_crc(gen.qr)


@pytest.mark.parametrize("bad_type", [20261231, date(2026, 12, 31)])
def test_expiry_validation_type_errors(bad_type):
    with pytest.raises(TypeError, match="expiry_date must be a str"):
        SgQRGenerator(VALID_PAYNOW_SGQR, expiry_date=bad_type)

    gen = SgQRGenerator(VALID_PAYNOW_SGQR)
    with pytest.raises(TypeError, match="expiry_date must be a str"):
        gen.change_expiry(bad_type)


@pytest.mark.parametrize(
    "bad_value",
    [
        "",
        "31129999",
        "2026-12-31",
        "2026123",
        "202612310",
        "20260229",
        "20261301",
        "00000101",
        "٢٠٢٦١٢٣١",
    ],
)
def test_expiry_validation_value_errors(bad_value):
    with pytest.raises(ValueError, match="Invalid expiry_date"):
        SgQRGenerator(VALID_PAYNOW_SGQR, expiry_date=bad_value)

    gen = SgQRGenerator(VALID_PAYNOW_SGQR)
    with pytest.raises(ValueError, match="Invalid expiry_date"):
        gen.change_expiry(bad_value)


def test_expiry_on_non_paynow_payload(caplog):
    minimal_sgqr = "00020101021153037025802SG63040000"
    with caplog.at_level(logging.WARNING, logger="sgqrgen.sgqrgen"):
        gen_none = SgQRGenerator(minimal_sgqr, expiry_date=None)
    assert caplog.records == []
    assert gen_none.decode_expiry() is None

    with caplog.at_level(logging.WARNING, logger="sgqrgen.sgqrgen"):
        gen_set = SgQRGenerator(minimal_sgqr, expiry_date="20261231")
    assert any(
        rec.levelno == logging.WARNING and "No PayNow template" in rec.message
        for rec in caplog.records
    )
    assert gen_set.decode_expiry() is None

    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="sgqrgen.sgqrgen"):
        gen_none.change_expiry("20261231")
    assert any(
        rec.levelno == logging.WARNING and "No PayNow template" in rec.message
        for rec in caplog.records
    )
    assert gen_none.decode_expiry() is None


def test_tag_59_na_preserved_by_default():
    sgqr = _make_paynow_sgqr_with_expiry("20261231", merchant_name="NA")
    gen = SgQRGenerator(sgqr)
    assert gen.decode_merchant_name() == "NA"
    assert SgQRGenerator.parse_sgqr(gen.qr)["59"] == "NA"
    _assert_valid_crc(gen.qr)


@pytest.mark.parametrize(
    "merchant_name",
    ["ACME PTE. LTD.", "A & B (SG)", "A" * 25],
)
def test_change_merchant_name_happy_path_and_chaining(merchant_name):
    sgqr = _make_paynow_sgqr_with_expiry("20261231", merchant_name="NA")
    gen = SgQRGenerator(sgqr)
    returned = gen.change_merchant_name(merchant_name)
    assert returned is gen
    assert gen.decode_merchant_name() == merchant_name
    assert SgQRGenerator.parse_sgqr(gen.qr)["59"] == merchant_name
    _assert_valid_crc(gen.qr)


@pytest.mark.parametrize("bad_type", [None, 123])
def test_change_merchant_name_type_errors(bad_type):
    gen = SgQRGenerator(VALID_PAYNOW_SGQR)
    with pytest.raises(TypeError, match="merchant name must be a str"):
        gen.change_merchant_name(bad_type)


@pytest.mark.parametrize(
    "bad_name",
    ["", "   ", "A" * 26, "ACME\nLTD", "ACME\tLTD", "咖啡"],
)
def test_change_merchant_name_value_errors(bad_name):
    gen = SgQRGenerator(VALID_PAYNOW_SGQR)
    with pytest.raises(ValueError):
        gen.change_merchant_name(bad_name)

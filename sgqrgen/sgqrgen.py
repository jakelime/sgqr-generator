"""Parse, modify and re-generate SGQR / PayNow payment QR codes.

SGQR is Singapore's unified payment QR standard. It follows the EMVCo
Merchant-Presented Mode (MPM) specification, where the payload is a flat
sequence of Tag-Length-Value (TLV) data objects::

    <tag:2 digits><length:2 digits><value:length chars>

Some values (e.g. Merchant Account Information, Tags 26-51) are themselves
TLV-encoded "templates" containing nested sub-tags.

Tags relevant to this module:

    ====  ==========================================================
    Tag   Meaning
    ====  ==========================================================
    00    Payload Format Indicator (always "01")
    01    Point of Initiation Method ("11" = static, "12" = dynamic)
    26-51 Merchant Account Information templates (PayNow lives here,
          identified by sub-tag 00 == "SG.PAYNOW")
    53    Transaction Currency (ISO 4217 numeric, e.g. "702" = SGD)
    54    Transaction Amount (e.g. "8.00")
    59    Merchant Name (typically truncated to 24 chars)
    62    Additional Data Field Template (sub-tag 01 = bill/reference)
    63    CRC-16/CCITT-FALSE checksum; must be the last object
    ====  ==========================================================

Typical usage::

    gen = SgQRGenerator(sgqr_str)
    gen.change_price(Decimal("8.00")).change_comments("membership")
    gen.output_qrcode("output-qrcode.png")
"""

import logging
import re
from datetime import date
from decimal import Decimal

import segno

from .enums import ISO_4217_CURRENCIES, PROXY_TYPES

lg = logging.getLogger(__name__)

# Matches any character outside ASCII alphanumeric, literal space, underscore, or hyphen.
# The hyphen stays at the end so it is treated literally; a literal space rejects \t and \n.
_INVALID_CHARS_PATTERN = re.compile(r"[^A-Za-z0-9 _-]")
# Matches exactly 8 ASCII digits (YYYYMMDD), rejecting Unicode digits that \d would allow.
_EXPIRY_DATE_PATTERN = re.compile(r"^[0-9]{8}$")
# Matches any character outside EMVCo printable ASCII (0x20-0x7E).
_INVALID_MERCHANT_NAME_CHARS_PATTERN = re.compile(r"[^\x20-\x7E]")


def validate_expiry_date(expiry_date: str) -> str:
    """Validate that a PayNow expiry date string is a valid calendar date in YYYYMMDD format.

    Args:
        expiry_date: Date string expected to contain 8 ASCII digits (``YYYYMMDD``).

    Returns:
        The original validated expiry date string unchanged.

    Raises:
        TypeError: If ``expiry_date`` is not a ``str``.
        ValueError: If ``expiry_date`` is not an 8-digit ASCII string or does not
            represent a valid calendar date.
    """
    if not isinstance(expiry_date, str):
        raise TypeError("expiry_date must be a str in YYYYMMDD format")
    if not _EXPIRY_DATE_PATTERN.fullmatch(expiry_date):
        raise ValueError(
            f"Invalid expiry_date {expiry_date!r}: must be an 8-digit YYYYMMDD string"
        )
    year = int(expiry_date[0:4])
    month = int(expiry_date[4:6])
    day = int(expiry_date[6:8])
    try:
        date(year, month, day)
    except ValueError as exc:
        raise ValueError(
            f"Invalid expiry_date {expiry_date!r}: not a valid calendar date in YYYYMMDD format"
        ) from exc
    return expiry_date


def validate_merchant_name(name: str, allowed_length: int = 25) -> str:
    """Validate a merchant name (EMVCo Tag 59).

    Allows printable ASCII characters (``0x20``-``0x7E``) up to
    ``allowed_length`` characters, rejecting empty/whitespace-only names,
    control characters, and non-ASCII characters.

    Args:
        name: The merchant name string to validate.
        allowed_length: Maximum allowed length (default 25 per EMVCo).

    Returns:
        The original validated merchant name string unchanged.

    Raises:
        TypeError: If ``name`` is not a ``str``.
        ValueError: If ``name`` is empty/whitespace-only, contains disallowed
            characters, or exceeds ``allowed_length``.
    """
    if not isinstance(name, str):
        raise TypeError("merchant name must be a str")
    if not name or not name.strip():
        raise ValueError("merchant name cannot be empty")
    if match := _INVALID_MERCHANT_NAME_CHARS_PATTERN.search(name):
        unique_invalid = "".join(
            dict.fromkeys(
                _INVALID_MERCHANT_NAME_CHARS_PATTERN.findall(name, match.start())
            )
        )
        raise ValueError(f"Invalid characters found: {unique_invalid!r}")
    if len(name) > allowed_length:
        raise ValueError(
            f"Length of merchant name must not exceed {allowed_length} characters."
        )
    return name


def validate_comments(text: str, allowed_length: int = 25) -> str:
    """Validate that a string is empty or contains only allowed ASCII characters.

    Allowed characters:
      - ASCII letters (`A-Z`, `a-z`)
      - ASCII digits (`0-9`)
      - Literal spaces (` `), underscores (`_`), and hyphens (`-`)

    Unlike ``\\w`` or ``^...$`` patterns, this restricts letters and digits to
    ASCII and rejects tabs, newlines (including trailing ``\\n``), and other
    whitespace characters.

    Args:
        text: The input string to validate. Empty strings are allowed.

    Returns:
        The original validated string unchanged.

    Raises:
        ValueError: If ``text`` contains one or more disallowed characters.

    Examples:
        >>> validate_string("")
        ''
        >>> validate_string("Hello_World-123")
        'Hello_World-123'
        >>> validate_string("bad@input!")
        Traceback (most recent call last):
            ...
        ValueError: Invalid characters found: '@!'
    """
    if match := _INVALID_CHARS_PATTERN.search(text):
        # Deduplicate invalid characters in first-seen order, starting from the first match.
        unique_invalid = "".join(
            dict.fromkeys(_INVALID_CHARS_PATTERN.findall(text, match.start()))
        )
        raise ValueError(f"Invalid characters found: {unique_invalid!r}")

    if len(text) > allowed_length:
        raise ValueError(
            f"Length of comments must not exceed {allowed_length} characters."
        )

    return text


class SgQRGenerator:
    """Load an existing SGQR payload, edit its fields and emit a valid new one.

    Every mutating method rebuilds :attr:`qr` immediately (including a fresh
    CRC), so :attr:`qr` is always a valid, ready-to-encode payload.
    Mutating methods return ``self`` to allow chaining.

    Attributes:
        qr: The current SGQR payload string, including the Tag 63 CRC.
        lock_comments: Whether the payment reference (Tag 62) should be
            non-editable in the payer's banking app.
        lock_amount: Whether the amount (Tag 54) should be non-editable in
            the payer's banking app.
        expiry_date: The PayNow expiry date (sub-tag 04) in ``YYYYMMDD``
            format, or ``None`` if omitted so the QR does not expire.
    """

    def __init__(
        self,
        initial_sgqr_str: str,
        lock_comments: bool = True,
        lock_amount: bool = True,
        expiry_date: str | None = None,
    ):
        """Parse ``initial_sgqr_str`` and apply the requested lock and expiry settings.

        Args:
            initial_sgqr_str: An existing SGQR payload, typically obtained by
                scanning a bank-generated PayNow QR code. Any existing CRC is
                discarded and recomputed.
            lock_comments: If True, mark the QR as dynamic (Tag 01 = "12") so
                banking apps treat the reference in Tag 62 as read-only.
                If False, mark it as static (Tag 01 = "11").
            lock_amount: If True, set the PayNow "amount editable" flag
                (sub-tag 03) to "0" so the payer cannot change the amount.
                If False, set it to "1".
            expiry_date: Optional PayNow expiry date (sub-tag 04) in
                ``YYYYMMDD`` format. If ``None`` (the default), sub-tag 04 is
                omitted entirely so the QR does not expire, per the PayNow
                specification. Any existing invalid non-``YYYYMMDD`` sub-tag 04
                value in ``initial_sgqr_str`` (such as ``"31129999"``) is
                stripped with a warning.

        Raises:
            TypeError: If ``expiry_date`` is not a ``str`` or ``None``.
            ValueError: If ``initial_sgqr_str`` is empty or None, or if
                ``expiry_date`` is not a valid ``YYYYMMDD`` calendar date.
        """
        if not initial_sgqr_str:
            raise ValueError("initial_sgqr_str cannot be empty")
        if expiry_date is not None:
            validate_expiry_date(expiry_date)
        self.lock_comments = lock_comments
        self.lock_amount = lock_amount
        self.expiry_date = expiry_date
        # Internal tag -> value map; the source of truth that `qr` is built from.
        self._tags = self.parse_sgqr(initial_sgqr_str)
        self._apply_locks()
        self._apply_expiry(warn_on_invalid_existing=True)
        self.qr = self.build_sgqr(self._tags)

    def _find_paynow_template(self) -> tuple[str, dict[str, str]] | None:
        """Locate and parse the PayNow Merchant Account Information template.

        EMVCo reserves Tags 26-51 for Merchant Account Information templates;
        PayNow is identified by sub-tag 00 equal to ``"SG.PAYNOW"``
        (case-insensitive).

        Returns:
            A ``(tag, sub_tags)`` tuple for the first matching PayNow template,
            where ``sub_tags`` is the decoded inner TLV dict, or ``None`` if no
            PayNow template is present.
        """
        for tag, val in self._tags.items():
            if not tag.isdigit() or not (26 <= int(tag) <= 51):
                continue
            sub_tags = self._parse_tlv(val)
            if sub_tags.get("00", "").upper() == "SG.PAYNOW":
                return tag, sub_tags
        return None

    def _apply_locks(self) -> None:
        """Write the lock settings into the internal tag map.

        - ``lock_comments`` -> Tag 01 (Point of Initiation Method).
        - ``lock_amount``   -> sub-tag 03 of the PayNow template.

        Note:
            Whether a reference is actually shown as read-only is decided by
            each banking app; EMVCo has no dedicated "lock reference" flag,
            so the dynamic-QR marker is the closest standard signal.

            If no PayNow template is found (e.g. a non-PayNow SGQR, or a
            malformed payload), ``lock_amount`` is silently not applied.
        """
        # Tag 01: "12" = dynamic (single-use, fields locked), "11" = static.
        self._tags["01"] = "12" if self.lock_comments else "11"

        paynow = self._find_paynow_template()
        if paynow is not None:
            tag, sub_tags = paynow
            # Sub-tag 03 (amount editable): "0" = locked, "1" = editable.
            sub_tags["03"] = "0" if self.lock_amount else "1"
            self._tags[tag] = self._build_tlv(sub_tags)

    def _apply_expiry(self, warn_on_invalid_existing: bool = False) -> None:
        """Apply :attr:`expiry_date` to PayNow sub-tag 04 in the internal tag map.

        When ``warn_on_invalid_existing`` is True and the PayNow template
        contains an invalid non-``YYYYMMDD`` sub-tag 04 value, a warning is
        logged and the invalid value is stripped. When :attr:`expiry_date` is
        ``None``, sub-tag 04 is omitted entirely so the QR does not expire.
        """
        paynow = self._find_paynow_template()
        if paynow is None:
            if self.expiry_date is not None:
                lg.warning("No PayNow template found; expiry_date not applied.")
            return
        tag, sub_tags = paynow
        if warn_on_invalid_existing and "04" in sub_tags:
            existing = sub_tags["04"]
            try:
                validate_expiry_date(existing)
            except ValueError:
                lg.warning(
                    "Stripping invalid PayNow expiry date (sub-tag 04): %r (expected YYYYMMDD format)",
                    existing,
                )
                sub_tags.pop("04", None)
        if self.expiry_date is None:
            sub_tags.pop("04", None)
        else:
            sub_tags["04"] = self.expiry_date
        self._tags[tag] = self._build_tlv(sub_tags)

    @staticmethod
    def _parse_tlv(tlv_str: str, stop_at_crc: bool = False) -> dict[str, str]:
        """Decode a TLV string into a ``{tag: value}`` dict.

        Parsing is lenient: it stops quietly at the first truncated or
        non-numeric length field instead of raising, and keeps whatever was
        decoded up to that point. Duplicate tags keep the last value.

        Args:
            tlv_str: The TLV-encoded string (top-level payload or a nested
                template value).
            stop_at_crc: If True, stop after Tag 63 (CRC), ignoring any
                trailing data. Use this for top-level payloads only, since
                "63" may be a legitimate sub-tag inside templates.

        Returns:
            A dict mapping 2-character tag IDs to their raw string values,
            in the order they appeared.
        """
        tags = {}
        i = 0
        while i < len(tlv_str):
            # Need at least 2 chars of tag + 2 chars of length.
            if i + 4 > len(tlv_str):
                break
            tag = tlv_str[i : i + 2]
            length_str = tlv_str[i + 2 : i + 4]
            try:
                length = int(length_str)
            except ValueError:
                break
            val = tlv_str[i + 4 : i + 4 + length]
            tags[tag] = val
            i += 4 + length
            if stop_at_crc and tag == "63":
                break
        return tags

    @staticmethod
    def _build_tlv(tags: dict[str, str]) -> str:
        """Encode a ``{tag: value}`` dict as a TLV string, ordered by tag ID.

        Sorting keeps Tag 00 first, as EMVCo requires. Lengths are written as
        2-digit character counts, so each value must be at most 99 chars.

        Args:
            tags: Mapping of 2-character tag IDs to string values.

        Returns:
            The concatenated TLV string.
        """
        parts = []
        for tag in sorted(tags.keys()):
            val = tags[tag]
            parts.append(f"{tag}{len(val):02d}{val}")
        return "".join(parts)

    @staticmethod
    def crc16(data: bytes) -> int:
        """Compute the CRC-16/CCITT-FALSE checksum required by EMVCo Tag 63.

        Parameters: polynomial 0x1021, initial value 0xFFFF, no input/output
        reflection, no final XOR.

        Args:
            data: Bytes to checksum. For SGQR this is the whole payload up to
                and including the ``"6304"`` tag/length prefix of Tag 63.

        Returns:
            The 16-bit checksum as an int (format with ``:04X`` for the
            payload).
        """
        crc = 0xFFFF
        for byte in data:
            crc ^= byte << 8
            for _ in range(8):
                if crc & 0x8000:
                    crc = (crc << 1) ^ 0x1021
                else:
                    crc <<= 1
                crc &= 0xFFFF  # keep it 16-bit
        return crc

    @staticmethod
    def parse_sgqr(sgqr_str: str) -> dict[str, str]:
        """Decode a top-level SGQR payload into a ``{tag: value}`` dict.

        Nested templates (e.g. Tag 26 PayNow, Tag 62) are returned as raw
        TLV strings; pass them to :meth:`_parse_tlv` to decode further.
        The CRC is returned as-is under ``"63"`` and is not verified.

        Args:
            sgqr_str: The full SGQR payload string.

        Returns:
            A dict mapping top-level tag IDs to their raw values.
        """
        return SgQRGenerator._parse_tlv(sgqr_str, stop_at_crc=True)

    @staticmethod
    def build_sgqr(tags: dict[str, str]) -> str:
        """Encode a ``{tag: value}`` dict as a complete SGQR payload.

        Any existing Tag 63 in ``tags`` is ignored; a fresh CRC is computed
        over the encoded payload plus the ``"6304"`` prefix and appended as
        the final data object.

        Args:
            tags: Mapping of top-level tag IDs to string values.

        Returns:
            A valid SGQR payload string ending with ``6304XXXX``.
        """
        non_crc_tags = {tag: val for tag, val in tags.items() if tag != "63"}
        # The CRC covers its own tag ID and length ("6304") but not its value.
        partial_str = SgQRGenerator._build_tlv(non_crc_tags) + "6304"
        crc_val = SgQRGenerator.crc16(partial_str.encode("utf-8"))
        return f"{partial_str}{crc_val:04X}"

    def change_price(self, amount: Decimal) -> "SgQRGenerator":
        """Set the transaction amount (Tag 54).

        A ``Decimal`` with exactly two decimal places is required to avoid
        float rounding surprises and ambiguous inputs like ``Decimal("8")``.

        Args:
            amount: The amount in SGD, e.g. ``Decimal("8.00")``.

        Returns:
            ``self``, for method chaining.

        Raises:
            TypeError: If ``amount`` is not a ``Decimal``.
            ValueError: If ``amount`` does not have exactly 2 decimal places,
                or is not greater than zero.
        """
        if not isinstance(amount, Decimal):
            raise TypeError("amount must be a Decimal instance")
        if amount.as_tuple().exponent != -2:
            raise ValueError("amount must have exactly 2 decimal places")
        if amount <= 0:
            raise ValueError("amount must be greater than zero")
        self._tags["54"] = f"{amount:.2f}"
        self.qr = self.build_sgqr(self._tags)
        return self

    def change_comments(self, msg: str = "") -> "SgQRGenerator":
        """Set or clear the payment reference shown to the payer (Tag 62).

        The message is stored as the Bill Number / Reference (sub-tag 01) of
        the Additional Data Field Template. This replaces the entire Tag 62,
        so any other sub-tags already present in it are discarded.

        Args:
            msg: The reference text, e.g. an invoice number. An empty string
                removes Tag 62 entirely.

        Returns:
            ``self``, for method chaining.
        """
        if not msg:
            self._tags.pop("62", None)
        else:
            msg = validate_comments(msg)
            # Tag 62 = Additional Data Field Template;
            # sub-tag 01 = Bill Number / Reference Number.
            sub_tag = "01"
            sub_len = f"{len(msg):02d}"
            tag_62_val = f"{sub_tag}{sub_len}{msg}"
            self._tags["62"] = tag_62_val
        self.qr = self.build_sgqr(self._tags)
        return self

    def change_expiry(self, expiry_date: str | None = None) -> "SgQRGenerator":
        """Set or clear the PayNow expiry date (sub-tag 04).

        Args:
            expiry_date: Expiry date string in ``YYYYMMDD`` format, or
                ``None`` to omit sub-tag 04 entirely so the QR does not expire.

        Returns:
            ``self``, for method chaining.

        Raises:
            TypeError: If ``expiry_date`` is not a ``str`` or ``None``.
            ValueError: If ``expiry_date`` is not a valid ``YYYYMMDD`` calendar
                date.
        """
        if expiry_date is not None:
            validate_expiry_date(expiry_date)
        self.expiry_date = expiry_date
        self._apply_expiry(warn_on_invalid_existing=False)
        self.qr = self.build_sgqr(self._tags)
        return self

    def change_merchant_name(self, name: str) -> "SgQRGenerator":
        """Set the merchant name (EMVCo Tag 59).

        Args:
            name: Merchant name using printable ASCII characters (up to 25
                characters per EMVCo). Cannot be empty or whitespace-only.

        Returns:
            ``self``, for method chaining.

        Raises:
            TypeError: If ``name`` is not a ``str``.
            ValueError: If ``name`` is empty/whitespace-only, contains
                non-printable or non-ASCII characters, or exceeds 25 chars.
        """
        validate_merchant_name(name)
        self._tags["59"] = name
        self.qr = self.build_sgqr(self._tags)
        return self

    def output_qrcode(
        self, outname: str = "output-qrcode.png", scale: int = 20, border: int = 2
    ):
        """Render the current payload (:attr:`qr`) to an image file.

        Args:
            outname: Output path. The format is inferred from the extension
                by ``segno`` (e.g. ``.png``, ``.svg``, ``.pdf``).
            scale: Size of each QR module in pixels (or units for vectors).
            border: Quiet-zone width in modules around the code.
        """
        qrcode = segno.make(self.qr)
        qrcode.save(outname, scale=scale, border=border)
        lg.info(f"generated qr code {outname=}")

    # decoders

    def decode_proxy_value(self) -> str | None:
        """Return the PayNow proxy value (sub-tag 02), prefixed with its type.

        Searches Merchant Account Information templates (Tags 26-51) for the
        ``SG.PAYNOW`` entry, extracts sub-tag 02, and labels it using
        :meth:`decode_proxy_type`:

        - UEN proxies -> ``"UEN: 202655343KHGS"`` (ACRA UEN plus optional
          3-character PayNow suffix).
        - Mobile proxies -> ``"Mobile: +6598765432"``.
        - If sub-tag 01 is absent, the raw sub-tag 02 value is returned
          without a prefix.

        Returns:
            The formatted proxy value string, or ``None`` if no PayNow
            template or sub-tag 02 is present.
        """
        paynow = self._find_paynow_template()
        if paynow is None:
            return None
        _, sub_tags = paynow
        value = sub_tags.get("02")
        if value is None:
            return None
        proxy_type = self.decode_proxy_type()
        if proxy_type:
            return f"{proxy_type}: {value}"
        return value

    def decode_proxy_type(self) -> str | None:
        """Return the PayNow proxy type (sub-tag 01) as a readable label.

        Known PayNow proxy type codes are mapped as follows:

        - ``"0"`` -> ``"Mobile"``
        - ``"2"`` -> ``"UEN"``
        - ``"3"`` -> ``"VPA"``

        Unrecognized codes are returned unchanged so callers can still inspect
        them without raising an error.

        Returns:
            The proxy type name (or raw code if unknown), or ``None`` if no
            PayNow template or sub-tag 01 is present.
        """
        paynow = self._find_paynow_template()
        if paynow is None:
            return None
        _, sub_tags = paynow
        raw = sub_tags.get("01")
        if raw is None:
            return None
        return PROXY_TYPES.get(raw, raw)

    def decode_currency(self) -> str | None:
        """Return the ISO 4217 alphabetic currency code for Tag 53.

        Maps common numeric ISO 4217 codes (e.g. ``"702"`` -> ``"SGD"``,
        ``"840"`` -> ``"USD"``).

        Returns:
            The 3-letter currency code, or ``None`` if Tag 53 is absent or
            contains an unrecognized code.
        """
        code = self._tags.get("53")
        if code is None:
            return None
        return ISO_4217_CURRENCIES.get(code)

    def decode_amount(self) -> str | None:
        """Return the transaction amount (Tag 54), prefixed with its currency.

        Uses :meth:`decode_currency` to prefix the amount (e.g.
        ``"SGD 0.01"``). If the currency cannot be resolved, falls back to
        returning the raw Tag 54 string (e.g. ``"0.01"``). Reflects updates
        made via :meth:`change_price`.

        Returns:
            The formatted amount string, or ``None`` if Tag 54 is absent.
        """
        amount = self._tags.get("54")
        if amount is None:
            return None
        currency = self.decode_currency()
        if currency is not None:
            return f"{currency} {amount}"
        return amount

    def decode_merchant_name(self) -> str | None:
        """Return the merchant name (Tag 59).

        SGQR/EMVCo issuers typically truncate the merchant name to 24
        characters (EMVCo allows up to 25).

        Returns:
            The merchant name string, or ``None`` if Tag 59 is absent.
        """
        return self._tags.get("59")

    def decode_expiry(self) -> str | None:
        """Return the PayNow expiry date (sub-tag 04) in ``YYYYMMDD`` format.

        Reflects initialization and updates made via :meth:`change_expiry`.

        Returns:
            The expiry date string, or ``None`` if no PayNow template or
            sub-tag 04 is present.
        """
        paynow = self._find_paynow_template()
        if paynow is None:
            return None
        _, sub_tags = paynow
        return sub_tags.get("04")

    def decode_payment_reference(self) -> str | None:
        """Return the bill / payment reference (Tag 62, sub-tag 01).

        Reads from the internal tag map, so it reflects any changes made via
        :meth:`change_comments`.

        Returns:
            The reference text string, or ``None`` if Tag 62 or sub-tag 01 is
            absent.
        """
        tag_62 = self._tags.get("62")
        if tag_62 is None:
            return None
        sub_tags = self._parse_tlv(tag_62)
        return sub_tags.get("01")

    # aliases
    decode_uen = decode_proxy_value

"""Small helpers shared across apps."""
import re

_BN_DIGITS = str.maketrans('০১২৩৪৫৬৭৮৯', '0123456789')

# Bangladeshi mobile numbers: 01[3-9] followed by 8 digits.
_BD_MOBILE_RE = re.compile(r'^01[3-9]\d{8}$')


def bn_to_en_digits(value):
    """'৫০০' -> '500' — people often type Bengali numerals on phones."""
    return (value or '').translate(_BN_DIGITS)


def normalize_bd_phone(raw):
    """
    Accepts 01XXXXXXXXX, 8801XXXXXXXXX, +880 1XXX-XXXXXX, Bengali digits…
    Returns the canonical local form '01XXXXXXXXX', or None if it isn't a
    valid Bangladeshi mobile number.
    """
    digits = re.sub(r'\D', '', bn_to_en_digits(raw))
    if digits.startswith('880'):
        digits = digits[2:]
    elif digits.startswith('80') and len(digits) == 12:
        digits = digits[1:]
    if _BD_MOBILE_RE.match(digits):
        return digits
    return None


def format_bd_phone(local_number, fmt='880'):
    """'01712345678' -> '8801712345678' / '+8801712345678' / '01712345678'."""
    if fmt == '01':
        return local_number
    if fmt == '+880':
        return '+88' + local_number
    return '88' + local_number


def csv_safe(value):
    """Stops spreadsheet formula injection: a cell starting with = + - @
    (or tab/CR) is prefixed with a quote so Excel shows it as text."""
    text = '' if value is None else str(value)
    if text and text[0] in ('=', '+', '-', '@', '\t', '\r'):
        return "'" + text
    return text

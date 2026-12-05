
import re


SGTIN_PATTERN = re.compile(
    r"^urn:epc:id:sgtin:(\d{6,12})\.(\d+)\.(.+)$"
)


def calculate_gs1_check_digit(number: str) -> str:
    """
    Calculate GS1 modulo-10 check digit.
    Input must contain exactly 13 digits for GTIN-14.
    """

    if not number.isdigit() or len(number) != 13:
        raise ValueError(
            "GTIN base must contain exactly 13 digits"
        )

    total = 0

    for position, digit in enumerate(reversed(number)):
        multiplier = 3 if position % 2 == 0 else 1
        total += int(digit) * multiplier

    check_digit = (10 - (total % 10)) % 10

    return str(check_digit)


def extract_sgtin_identifier(epc: str) -> dict:
    """
    Extract GTIN-14 and serial number from an SGTIN EPC URI.
    """

    if not isinstance(epc, str) or not epc.strip():
        raise ValueError("EPC identifier is required")

    epc = epc.strip()

    match = SGTIN_PATTERN.fullmatch(epc)

    if not match:
        raise ValueError(
            f"Unsupported or invalid SGTIN identifier: {epc}"
        )

    company_prefix = match.group(1)
    item_reference = match.group(2)
    serial_number = match.group(3)

    if not serial_number:
        raise ValueError("Serial number is missing")

    if not item_reference.isdigit():
        raise ValueError("Item reference must contain digits")

    gtin_base = company_prefix + item_reference

    if len(gtin_base) != 13:
        raise ValueError(
            "Invalid SGTIN partition: company prefix and "
            "item reference must form 13 digits"
        )

    gtin = (
        gtin_base
        + calculate_gs1_check_digit(gtin_base)
    )

    return {
        "epc": epc,
        "scheme": "SGTIN",
        "company_prefix": company_prefix,
        "item_reference": item_reference,
        "gtin": gtin,
        "serial_number": serial_number,
    }


def extract_epc_list(epc_list: list) -> dict:
    """
    Extract supported SGTIN identifiers from EPCIS epcList.
    Unsupported identifiers are reported separately.
    """

    if not isinstance(epc_list, list):
        raise ValueError("epcList must be a list")

    identifiers = []
    unsupported = []

    for epc in epc_list:
        try:
            identifier = extract_sgtin_identifier(epc)
            identifiers.append(identifier)

        except ValueError as exc:
            unsupported.append({
                "epc": epc,
                "reason": str(exc),
            })

    return {
        "identifiers": identifiers,
        "unsupported": unsupported,
        "count": len(identifiers),
    }

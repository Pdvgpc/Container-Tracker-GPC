"""Container contents and port labels, independent of the Streamlit interface."""

import json
import re
from decimal import Decimal, InvalidOperation


CONTENT_FIELDS = (
    "client_number", "article", "size", "quantity", "unit", "cases", "plants_per_pot",
)
CONTENT_UNITS = ("Pieces", "Pots")
PORT_OPTIONS = {"origin_port": ("Xiamen",), "destination_port": ("Rotterdam",)}
PORT_ALIASES = {
    "origin_port": {"xiamen": "Xiamen", "xiamen port": "Xiamen"},
    "destination_port": {"rtm": "Rotterdam", "rotterdam": "Rotterdam", "rotterdam port": "Rotterdam"},
}


def canonical_port(value, field):
    text = str(value or "").strip()
    return PORT_ALIASES[field].get(text.casefold(), text)


def _text(value):
    return "" if value is None else str(value).strip()


def _integer(value, label, row_number):
    if value is None or value == "":
        return None
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise ValueError(f"Row {row_number}: {label} must be a positive whole number.") from None
    if not number.is_finite() or number < 1 or number != number.to_integral_value():
        raise ValueError(f"Row {row_number}: {label} must be a positive whole number.")
    return int(number)


def validate_content_rows(rows):
    """Normalize typed rows while retaining unknown quantities as None."""
    if not isinstance(rows, list):
        raise ValueError("Container contents must be a list of rows.")
    result = []
    for position, row in enumerate(rows, 1):
        if not isinstance(row, dict) or set(row) - set(CONTENT_FIELDS):
            raise ValueError(f"Row {position}: unsupported container contents.")
        # A newly inserted row can contain only the default unit.
        if all(not _text(row.get(field)) for field in CONTENT_FIELDS if field != "unit"):
            continue
        client = _text(row.get("client_number"))
        article = _text(row.get("article"))
        if not re.fullmatch(r"[0-9]+", client):
            raise ValueError(f"Row {position}: enter a client number using digits only.")
        if not article:
            raise ValueError(f"Row {position}: enter the plant name.")
        unit = _text(row.get("unit")) or "Pieces"
        if unit not in CONTENT_UNITS:
            raise ValueError(f"Row {position}: choose Pieces or Pots.")
        result.append({
            "client_number": client,
            "article": article,
            "size": _text(row.get("size")),
            "quantity": _integer(row.get("quantity"), "quantity", position),
            "unit": unit,
            "cases": _integer(row.get("cases"), "wooden cases", position),
            "plants_per_pot": _integer(row.get("plants_per_pot"), "plants per pot", position),
        })
    return result


def decode_contents(value):
    if value is None or not str(value).strip():
        return []
    try:
        rows = json.loads(value)
    except (TypeError, ValueError):
        raise ValueError("The saved container contents could not be read.") from None
    return validate_content_rows(rows)


def encode_contents(rows):
    return json.dumps(validate_content_rows(rows), ensure_ascii=False, separators=(",", ":"))


def contents_summary(items):
    lines = []
    for item in items:
        parts = [f"Client {item['client_number']}", item["article"]]
        if item["size"]:
            parts.append(item["size"])
        if item["quantity"] is not None:
            parts.append(f"{item['quantity']:,} {item['unit'].lower()}")
        else:
            parts.append("Quantity not specified")
        if item["cases"] is not None:
            parts.append(f"{item['cases']} wooden cases")
        if item["plants_per_pot"] is not None:
            parts.append(f"{item['plants_per_pot']} plants/pot")
        lines.append(" | ".join(parts))
    return "\n".join(lines)


def content_display(row):
    """Build display-only fields without modifying stored or legacy Notes."""
    try:
        items = decode_contents(row.get("contents_json", ""))
    except ValueError:
        return "", "Contents need review - open Edit."
    clients = {item["client_number"] for item in items}
    if not items:
        clients.update(re.findall(r"\bCLIENT\s*(?:NO\.?)?\s*:?\s*(\d+)\b", row.get("notes", ""), re.I))
    return ", ".join(sorted(clients)), contents_summary(items)

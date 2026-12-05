from datetime import date, datetime
import re

from config import DATE_FORMATS

# ==================================================
# 2. GENERAL HELPERS
# ==================================================

def clean(value):
    if value is None:
        return ""

    if isinstance(value, datetime):
        return value.strftime("%m-%d-%Y %H:%M:%S")

    if isinstance(value, date):
        return value.strftime("%m-%d-%Y")

    return str(value).strip()


def parse_date(value):
    if isinstance(value, datetime):
        return value

    if isinstance(value, date):
        return datetime.combine(value, datetime.min.time())

    text = clean(value)

    if not text:
        return None

    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            pass

    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def os_date(value):
    parsed = parse_date(value)
    return parsed.strftime("%m-%d-%Y") if parsed else ""


def os_collection_date(value):
    """
    Collection Date format:
        MM-dd-yyyy HH:mm

    Example:
        06-19-2026 15:26
    """
    parsed = parse_date(value)

    if not parsed:
        return ""

    return parsed.strftime("%m-%d-%Y %H:%M")


def pv_key(value):
    return re.sub(
        r"\s+",
        " ",
        clean(value)
    ).strip(" ,;:-").casefold()


def pathologic_diagnosis(value, pv_values):
    """Extract text after the first ':' from FINAL_DX_COMMENT."""
    value = clean(value)

    if ":" not in value:
        return "", ""

    diagnosis = value.split(":", 1)[1]
    diagnosis = re.sub(r"\s+", " ", diagnosis).strip(" *.-\\\t")

    # EDW diagnoses are generally uppercase. Normalize unmatched review
    # values to sentence case, while matched values retain the OS PV spelling.
    diagnosis = diagnosis.lower()

    first_letter = re.search(r"[a-z]", diagnosis)

    if first_letter:
        index = first_letter.start()
        diagnosis = (
            diagnosis[:index]
            + diagnosis[index].upper()
            + diagnosis[index + 1:]
        )

    return diagnosis, pv_values.get(pv_key(diagnosis), "")


def original_pathologic_diagnosis(value):
    """Retain the source diagnosis text after the first ':' only."""
    value = clean(value)

    return (
        value.split(":", 1)[1].strip()
        if ":" in value
        else value
    )


def stain_type(value):
    """Clean TASK_NAME directly for the Slide Processing Event template."""
    value = clean(value)

    if not value or value.casefold() == "block":
        return ""

    base = re.sub(
        r"\s*\((?:DPL|ARUP)\)\s*",
        " ",
        value,
        flags=re.IGNORECASE
    )
    base = re.sub(r"\s+", " ", base).strip(" ,;:-")

    return re.sub(
        r"\s+by\b.*$",
        "",
        base,
        flags=re.IGNORECASE
    ).strip(" ,;:-")


def staining_method(value):
    """Extract the method after "by" directly from TASK_NAME."""
    value = clean(value)
    match = re.search(r"\s+by\s+(.+)$", value, re.IGNORECASE)

    if not match:
        return ""

    source_method = re.sub(
        r"\s*\((?:DPL|ARUP)\)\s*",
        " ",
        match.group(1),
        flags=re.IGNORECASE
    )
    source_method = re.sub(
        r"\s+",
        " ",
        source_method
    ).strip(" ,;:-")

    # Method qualifiers such as "(DAB Detection)" are not methods.
    source_method = re.sub(
        r"\s*\([^)]*\)\s*",
        " ",
        source_method
    )

    return re.sub(r"\s+", " ", source_method).strip(" ,;:-")




from collections import defaultdict

from config import SLIDE_PARENT_SUFFIX
from helpers import clean

# ==================================================
# 5. SPECIMEN LABELS AND HIERARCHY
# ==================================================

def identifiers(record):
    values = []

    for field in (
        "CASE_NUM",
        "SPECIMEN_ID",
        "BLOCK_NAME",
        "SLIDE_NAME"
    ):
        value = clean(record.get(field))

        if value.casefold() in {
            "*not applicable",
            "*unknown"
        }:
            value = ""

        values.append(value)

    return tuple(values)


def normalize_component(case, value):
    value = clean(value)

    if not value or value == case:
        return ""

    for prefix in (
        f"{case} ",
        f"{case}-"
    ):
        if value.startswith(prefix):
            return value[len(prefix):].strip()

    return value


def specimen_entries(record):
    case, tissue, block, slide = identifiers(record)

    if not case or not tissue:
        return []

    tissue_suffix = normalize_component(
        case,
        tissue
    )

    if not tissue_suffix:
        return []

    tissue_label = f"{case}-{tissue_suffix}"

    result = [
        (
            (case, tissue, "TISSUE"),
            tissue_label,
            "Fresh Tissue",
            "New",
            ""
        )
    ]

    if not block:
        return result

    block_suffix = normalize_component(
        case,
        block
    )

    if not block_suffix:
        return result

    block_label = f"{case}-{block_suffix}"

    result.append((
        (case, tissue, block, "BLOCK"),
        block_label,
        "Fixed Tissue Block",
        "Derived",
        tissue_label
    ))

    if not slide:
        return result

    slide_parent = (
        f"{block_label}-{SLIDE_PARENT_SUFFIX}"
    )

    result.append((
        (case, tissue, block, "SLIDE_PARENT"),
        slide_parent,
        "Slide Parent",
        "Derived",
        block_label
    ))

    slide_suffix = normalize_component(
        case,
        slide
    )

    for prefix in (
        f"{block_suffix}-",
        f"{block_suffix} "
    ):
        if slide_suffix.startswith(prefix):
            slide_suffix = slide_suffix[len(prefix):]
            break

    if not slide_suffix:
        return result

    slide_label = (
        f"{block_label}-{slide_suffix}"
    )

    result.append((
        (case, tissue, block, slide, "SLIDE"),
        slide_label,
        "Slide Aliquot",
        "Aliquot",
        slide_parent
    ))

    return result


def build_hierarchy(records, mapped_rows):
    hierarchy = {}
    source_index = defaultdict(list)
    label_owners = {}
    issues = set()

    for row_number, (source, mapped) in enumerate(
        zip(records, mapped_rows),
        start=2
    ):
        entries = specimen_entries(source)

        if not entries:
            issues.add((
                "Missing case or tissue identifier",
                str(row_number)
            ))
            continue

        case, tissue, block, slide = identifiers(
            source
        )

        if slide and not block:
            issues.add((
                "Slide without block",
                str(row_number)
            ))

        if block and not any(
            entry[2] == "Fixed Tissue Block"
            for entry in entries
        ):
            issues.add((
                "Invalid block identifier",
                str(row_number)
            ))

        if slide and not any(
            entry[2] == "Slide Aliquot"
            for entry in entries
        ):
            issues.add((
                "Invalid slide identifier",
                str(row_number)
            ))

        for key, label, level, lineage, parent in entries:
            source_index[key].append(
                (source, mapped)
            )

            if key in hierarchy:
                continue

            if label in label_owners:
                if label_owners[label] != key:
                    issues.add((
                        "Duplicate specimen label",
                        label
                    ))
                continue

            label_owners[label] = key

            hierarchy[key] = {
                "_key": key,
                "Case Number": case,
                "Specimen Label": label,
                "Specimen Level": level,
                "Lineage": lineage,
                "Parent Specimen Label": parent
            }

    return (
        list(hierarchy.values()),
        source_index,
        sorted(issues)
    )


def validate_hierarchy(rows):
    positions = {
        row["Specimen Label"]: i
        for i, row in enumerate(rows)
    }

    issues = []

    if len(positions) != len(rows):
        issues.append(
            "Duplicate specimen labels"
        )

    for i, row in enumerate(rows):
        label = row["Specimen Label"]
        parent = row["Parent Specimen Label"]
        lineage = row["Lineage"]

        if lineage == "New" and parent:
            issues.append(
                f"New specimen has parent: {label}"
            )

        if lineage != "New" and not parent:
            issues.append(
                f"Missing parent: {label}"
            )

        if parent and parent not in positions:
            issues.append(
                f"Parent not found: {label}"
            )

        if parent in positions and positions[parent] >= i:
            issues.append(
                f"Parent after child: {label}"
            )

    return issues




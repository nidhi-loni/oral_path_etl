from collections import defaultdict
import re

from config import (
    CP, DEFAULT_GENDER, DEFAULT_RACE_ETHNICITY, EVENT_LABEL, MICRO,
    ORIGINAL_PATH_DX, PATH_DX, MRN_SITE
)
from helpers import (
    clean, os_collection_date, os_date, parse_date, stain_type,
    staining_method
)
from hierarchy import identifiers, specimen_entries
from io_utils import unique

# ==================================================
# 6. VISIT RECORDS
# ==================================================

def build_visits(records, issues):
    groups = defaultdict(list)

    for record in records:
        case = clean(record.get("CASE_NUM"))

        if case:
            groups[case].append(record)

    visits = []
    lookup = {}

    for case, rows in groups.items():
        ppid = unique(
            [r.get("PAT_ID") for r in rows],
            "Visit PPID conflict",
            case,
            issues
        )

        zip_code = unique(
            [r.get("ZIP") for r in rows],
            "Visit ZIP conflict",
            case,
            issues
        )

        dates = []

        for record in rows:
            raw = record.get(
                "SPEC_DTM_COLLECTED"
            )

            parsed = parse_date(raw)

            if parsed:
                dates.append(parsed)

            elif clean(raw):
                issues.add((
                    "Invalid collection date",
                    clean(raw)
                ))

        visit_date = (
            min(dates) if dates else None
        )

        if visit_date is None:
            issues.add((
                "Missing visit date",
                case
            ))

        visits.append({
            "CP Short Title": CP,
            "Name": case,
            "Oral Path Visit Ext#ZIP Code": zip_code
        })

        lookup[case] = {
            "ppid": ppid,
            "visit_date": visit_date
        }

    return visits, lookup


# ==================================================
# 7. MASTER SPECIMEN RECORDS
# ==================================================

def build_master(
    records,
    hierarchy,
    source_index,
    visit_lookup,
    diagnoses,
    type_mapping,
    issues
):
    participant_dates = defaultdict(list)

    for record in records:
        ppid = clean(
            record.get("PAT_ID")
        )

        dt = parse_date(
            record.get("SPEC_DTM_COLLECTED")
        )

        if ppid and dt:
            participant_dates[ppid].append(dt)

    registration = {
        ppid: min(dates)
        for ppid, dates in participant_dates.items()
    }

    rows = []

    for specimen in hierarchy:
        key = specimen["_key"]
        label = specimen["Specimen Label"]
        level = specimen["Specimen Level"]
        case = specimen["Case Number"]
        candidates = source_index.get(key, [])

        if not candidates:
            issues.add((
                "Missing specimen source",
                label
            ))
            continue

        rule = type_mapping.get(level)

        if not rule:
            issues.add((
                "Missing specimen type mapping",
                level
            ))
            continue

        if clean(rule["lineage"]) != specimen["Lineage"]:
            issues.add((
                "Specimen lineage mismatch",
                level
            ))

        if clean(rule["status"]).upper() != "CONFIRMED":
            issues.add((
                "Specimen type requires testing",
                level
            ))

        visit = visit_lookup.get(case, {})
        ppid = visit.get("ppid", "")

        row = {
            "CP Short Title": CP,
            "PPID": ppid,
            "Registration Date": os_date(
                registration.get(ppid)
            ),
            "Visit Name": case,
            "Event Label": EVENT_LABEL,
            "Visit Date": os_date(
                visit.get("visit_date")
            ),
            "Specimen Label": label,
            "Class": clean(rule["os_class"]),
            "Type": clean(rule["os_type"]),
            "Lineage": specimen["Lineage"],
            "Parent Specimen Label": (
                specimen["Parent Specimen Label"]
            )
        }

        # Participant fields
        for field in (
            "First Name",
            "Last Name",
            "Middle Name",
            "Date Of Birth",
            "Gender",
            "PMI#1#Site Name",
            "PMI#1#MRN",
            "Ethnicity#1"
        ):
            row[field] = unique(
                [m.get(field) for _, m in candidates],
                f"Conflicting participant field: {field}",
                label,
                issues
            )

        # Gender: Not Specified only when source blank.
        if not row["Gender"]:
            if not any(
                clean(source.get("PATIENT_SEX"))
                for source, _ in candidates
            ):
                row["Gender"] = DEFAULT_GENDER

        # Ethnicity: Not Reported when source blank.
        if not row["Ethnicity#1"]:
            if not any(
                clean(source.get("ETHNIC_GROUP"))
                for source, _ in candidates
            ):
                row["Ethnicity#1"] = (
                    DEFAULT_RACE_ETHNICITY
                )

        # Race fields
        race_fields = {
            field
            for _, mapped in candidates
            for field in mapped
            if re.fullmatch(r"Race#\d+", field)
        }

        for field in sorted(race_fields):
            row[field] = unique(
                [m.get(field) for _, m in candidates],
                f"Conflicting race: {field}",
                label,
                issues
            )

        # Race#1 must have Not Reported
        # when FIRST_RACE is missing.
        if not row.get("Race#1"):
            if not any(
                clean(source.get("FIRST_RACE"))
                for source, _ in candidates
            ):
                row["Race#1"] = (
                    DEFAULT_RACE_ETHNICITY
                )

        # Race#2 and Race#3 remain blank
        # when no additional races are reported.

        # Collection Date
        dates = [
            parse_date(
                source.get("SPEC_DTM_COLLECTED")
            )
            for source, _ in candidates
        ]

        dates = [
            d for d in dates if d
        ]

        row["Collection Date"] = (
            os_collection_date(min(dates))
            if dates else ""
        )

        if not dates:
            issues.add((
                "Missing collection date",
                label
            ))

        # Specimen-specific fields
        for field, category in (
            ("Anatomic Site", "Conflicting Anatomic Site"),
            ("Laterality", "Conflicting Laterality"),
            (MICRO, "Multiple microscopic descriptions"),
            (PATH_DX, "Multiple pathologic diagnoses"),
            (
                ORIGINAL_PATH_DX,
                "Multiple original pathologic diagnoses"
            )
        ):
            row[field] = unique(
                [m.get(field) for _, m in candidates],
                category,
                label,
                issues
            )

        row.update({
            f"Clinical Diagnosis#{i}": value
            for i, value in enumerate(
                diagnoses.get(case, []),
                start=1
            )
        })

        rows.append(row)

    return rows


# ==================================================
# 8. SLIDE PROCESSING EVENTS
# ==================================================

def build_stain_events(
    records,
    hierarchy,
    issues
):
    slides = {
        row["_key"]: row["Specimen Label"]
        for row in hierarchy
        if row["Specimen Level"] == "Slide Aliquot"
    }

    stains_by_slide = defaultdict(list)
    methods_by_slide = defaultdict(list)

    for record in records:
        case, tissue, block, slide = identifiers(
            record
        )

        if not all((
            case,
            tissue,
            block,
            slide
        )):
            continue

        key = (
            case,
            tissue,
            block,
            slide,
            "SLIDE"
        )

        label = slides.get(key)

        if not label:
            issues.add((
                "Stain slide not found",
                str(key)
            ))
            continue

        name = clean(
            record.get("TASK_NAME")
        )

        if not name or name.casefold() == "block":
            continue

        value = stain_type(name)

        if value not in stains_by_slide[label]:
            stains_by_slide[label].append(value)

        method = staining_method(name)

        if method and method not in methods_by_slide[label]:
            methods_by_slide[label].append(method)

    rows = []

    for label in sorted(stains_by_slide):
        stains = stains_by_slide[label]
        methods = methods_by_slide[label]

        if len(methods) > 1:
            issues.add((
                "Multiple staining methods on slide",
                label
            ))

        row = {
            "CP Short Title": CP,
            "Specimen Label": label,
            "Method": methods[0] if methods else "",
            "Stain type": (
                stains[0] if stains else ""
            ),
            "Date": ""
        }

        row.update({
            f"Stain type#{i}": value
            for i, value in enumerate(
                stains[1:],
                start=2
            )
        })

        rows.append(row)

    approved_count = sum(
        bool(stains)
        for stains in stains_by_slide.values()
    )

    return rows, approved_count




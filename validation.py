from collections import defaultdict

from config import DEFAULT_GENDER, PARTICIPANT_FIELDS
from helpers import clean, parse_date
from hierarchy import specimen_entries

# ==================================================
# 9. PARTICIPANT RECONCILIATION
# ==================================================

def filter_importable_rows(master, visits, stains, records):
    """Exclude specimens without collection dates from every import file.

    OpenSpecimen requires a collected specimen to have a collection date.
    A derived specimen cannot be imported when its parent was excluded, so
    that exclusion is propagated through the specimen hierarchy.  The source
    records and the exclusion audit remain available outside the import files.
    """
    importable_master = []
    importable_labels = set()
    exclusions = []

    for row in master:
        label = clean(row.get("Specimen Label"))
        parent = clean(row.get("Parent Specimen Label"))

        if not clean(row.get("Collection Date")):
            reason = "Missing Collection Date"
        elif parent and parent not in importable_labels:
            reason = "Parent specimen excluded"
        else:
            importable_master.append(row)
            importable_labels.add(label)
            continue

        exclusions.append({
            "Specimen Label": label,
            "Parent Specimen Label": parent,
            "Visit Name": clean(row.get("Visit Name")),
            "Exclusion Reason": reason,
        })

    importable_visits = {
        clean(row.get("Visit Name"))
        for row in importable_master
        if clean(row.get("Visit Name"))
    }

    importable_visit_rows = [
        row for row in visits
        if clean(row.get("Name")) in importable_visits
    ]

    importable_stains = [
        row for row in stains
        if clean(row.get("Specimen Label")) in importable_labels
    ]

    validation_records = []

    for record in records:
        labels = {
            label
            for _, label, _, _, _ in specimen_entries(record)
        }

        if labels & importable_labels:
            validation_records.append(record)

    return (
        importable_master,
        importable_visit_rows,
        importable_stains,
        exclusions,
        validation_records,
    )


def validate_participants(records, master):
    source_people = defaultdict(list)
    master_people = defaultdict(list)
    issues = []

    for row in records:
        ppid = clean(
            row.get("PAT_ID")
        )

        if ppid:
            source_people[ppid].append(row)
        else:
            issues.append(
                "EDW row has missing PAT_ID"
            )

    for row in master:
        ppid = clean(
            row.get("PPID")
        )

        if ppid:
            master_people[ppid].append(row)
        else:
            issues.append(
                "Master row has missing PPID"
            )

    source_ids = set(source_people)
    master_ids = set(master_people)

    for ppid in sorted(
        source_ids - master_ids
    ):
        issues.append(
            f"Missing participant: {ppid}"
        )

    for ppid in sorted(
        master_ids - source_ids
    ):
        issues.append(
            f"Extra participant: {ppid}"
        )

    for ppid in sorted(
        source_ids & master_ids
    ):
        for src, dst in PARTICIPANT_FIELDS.items():

            def normalized(value):
                if src == "BIRTH_DATE":
                    parsed = parse_date(value)

                    return (
                        parsed.date().isoformat()
                        if parsed else clean(value)
                    )

                return clean(value)

            original = {
                normalized(r.get(src))
                for r in source_people[ppid]
                if clean(r.get(src))
            }

            output = {
                normalized(r.get(dst))
                for r in master_people[ppid]
                if clean(r.get(dst))
            }

            # Gender can legitimately default.
            if src == "PATIENT_SEX" and not original:
                output.discard(DEFAULT_GENDER)

            if len(original) > 1:
                issues.append(
                    f"Conflicting EDW {src}: {ppid}"
                )

            if len(output) > 1:
                issues.append(
                    f"Conflicting Master {dst}: {ppid}"
                )

            if original != output:
                issues.append(
                    f"Value mismatch {dst}: {ppid}"
                )

    def ownership(
        rows,
        id_field,
        owner_field
    ):
        result = defaultdict(set)

        for row in rows:
            key = clean(
                row.get(id_field)
            )

            owner = clean(
                row.get(owner_field)
            )

            if key and owner:
                result[key].add(owner)

        return result

    source_visits = ownership(
        records,
        "CASE_NUM",
        "PAT_ID"
    )

    master_visits = ownership(
        master,
        "Visit Name",
        "PPID"
    )

    for case in sorted(
        set(source_visits)
        | set(master_visits)
    ):
        if (
            source_visits[case]
            != master_visits[case]
        ):
            issues.append(
                f"Visit participant mismatch: {case}"
            )

    source_specimens = defaultdict(set)

    master_specimens = ownership(
        master,
        "Specimen Label",
        "PPID"
    )

    for record in records:
        for _, label, _, _, _ in specimen_entries(
            record
        ):
            source_specimens[label].add(
                clean(record.get("PAT_ID"))
            )

    for label in sorted(
        set(source_specimens)
        | set(master_specimens)
    ):
        if (
            source_specimens[label]
            != master_specimens[label]
        ):
            issues.append(
                f"Specimen participant mismatch: {label}"
            )

    return {
        "source_unique_participants": len(
            source_ids
        ),
        "master_unique_participants": len(
            master_ids
        ),
        "participant_validation_issues": issues
    }




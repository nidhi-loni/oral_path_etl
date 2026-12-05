from collections import defaultdict
import re

from config import (
    CP, DEFAULT_GENDER, DEFAULT_RACE_ETHNICITY, ICD_CODE, ICD_MARKER, MICRO,
    ORIGINAL_PATH_DX, PATH_DX, MRN_SITE
)
from helpers import clean, original_pathologic_diagnosis, os_date, parse_date
from mappings import translate_pv

def clean_site(value):
    """Preserve TISSUE_SITE text and derive laterality when unambiguous."""
    site = clean(value)

    # Explicit source text takes priority over tooth-number inference.
    stated_sides = {
        match.group(1).title()
        for match in re.finditer(r"\b(Left|Right)\b", site, re.I)
    }

    if len(stated_sides) == 1:
        return site, next(iter(stated_sides))

    if stated_sides:
        return site, ""

    # Universal tooth numbering: 1-8 and 25-32 are right-side teeth;
    # 9-24 are left-side teeth. Do not infer across both sides.
    tooth_numbers = {
        int(match.group(1))
        for match in re.finditer(r"#\s*(\d{1,2})\b", site)
        if 1 <= int(match.group(1)) <= 32
    }
    inferred_sides = {
        "Right" if number <= 8 or number >= 25 else "Left"
        for number in tooth_numbers
    }

    laterality = (
        next(iter(inferred_sides))
        if len(inferred_sides) == 1
        else ""
    )

    return site, laterality


def microscopic(value):
    text = clean(value)
    marker = ICD_MARKER.search(text)
    codes = []

    if marker:
        codes = list(dict.fromkeys(
            m.group().upper()
            for m in ICD_CODE.finditer(
                text[marker.end():]
            )
        ))

        text = text[:marker.start()].strip()

    if ":" in text:
        text = re.split(r"::?", text, maxsplit=1)[1]

    return text.strip(), codes


def translate_race(value, mapping, issues, default=""):
    """Map EDW race variants to the approved OpenSpecimen race values.

    Explicit rows in race_mapping.csv take priority.  The family rules cover
    newly arriving EDW subcategories without creating an invalid OS value.
    """
    source = clean(value)

    if not source:
        return default

    rule = mapping.get(source)

    if rule:
        return clean(rule.get("os_value"))

    normalized = source.casefold()

    family_rules = (
        (
            (
                "american indian",
                "alaska native",
            ),
            "American Indian or Alaska Native",
        ),
        (("asian",), "Asian"),
        (("black",), "Black or African American"),
        (
            (
                "native hawaiian",
                "other pacific islander",
            ),
            "Native Hawaiian or Other Pacific Islander",
        ),
        (("white",), "White"),
        (
            (
                "hispanic",
                "middle eastern or north african",
                "other",
                "accurate identification not listed",
            ),
            "Other race not listed",
        ),
        (
            (
                "choose not to disclose",
                "unreported",
                "user did not ask",
            ),
            "Not Reported",
        ),
        (("unknown", "unable to obtain"), "Unknown"),
    )

    for prefixes, os_value in family_rules:
        if any(normalized.startswith(prefix) for prefix in prefixes):
            return os_value

    issues.add(("Race", source))
    return ""


def translate_records(
    records,
    mappings,
    issues
):
    mapped_rows = []

    fields = {
        src: clean(row["os_field"])
        for src, row in mappings["fields"].items()
    }

    for source in records:
        mapped = {}

        # Direct field mapping
        for src, target in fields.items():
            value = source.get(src)

            if target == "Date Of Birth":
                parsed = parse_date(value)

                if clean(value) and not parsed:
                    issues.add((
                        "Invalid Date Of Birth",
                        clean(value)
                    ))

                mapped[target] = os_date(value)

            else:
                mapped[target] = clean(value)

        mapped["CP Short Title"] = CP
        mapped["PMI#1#Site Name"] = MRN_SITE

        # Gender: retain existing rule.
        if not mapped.get("Gender"):
            mapped["Gender"] = DEFAULT_GENDER

        # Race#1 defaults to Not Reported.
        # Race#2 and Race#3 remain blank if missing.
        for i, field in enumerate(
            (
                "FIRST_RACE",
                "SECOND_RACE",
                "THIRD_RACE"
            ),
            start=1
        ):
            mapped[f"Race#{i}"] = translate_race(
                source.get(field),
                mappings["race"],
                issues,
                default=(
                    DEFAULT_RACE_ETHNICITY
                    if i == 1 else ""
                )
            )

        # Ethnicity defaults to Not Reported.
        mapped["Ethnicity#1"] = translate_pv(
            source.get("ETHNIC_GROUP"),
            mappings["ethnicity"],
            "Ethnicity",
            issues,
            default=DEFAULT_RACE_ETHNICITY
        )

        # Clean the dedicated source field directly; do not apply PV mapping.
        site, laterality = clean_site(source.get("TISSUE_SITE"))
        mapped["Anatomic Site"] = site
        mapped["Laterality"] = laterality

        # Clean Microscopic Description. Remove original EDW ICD-10
        # codes, but do not translate them.
        description, _ = microscopic(
            source.get("MICROSCOPIC_DESC_COMMENT")
        )

        mapped[MICRO] = description

        # Preserve source diagnosis text after the specimen/site prefix.
        # Standardized Pathological Diagnosis remains blank until a separate
        # mapping and validation workflow is approved.
        mapped[PATH_DX] = ""
        mapped[ORIGINAL_PATH_DX] = original_pathologic_diagnosis(
            source.get("FINAL_DX_COMMENT")
        )

        mapped_rows.append(mapped)

    return mapped_rows


def clinical_diagnoses(records, icd_mapping, issues):
    """Translate CASE_DX ICD-10 codes to approved Clinical Diagnosis PVs."""
    diagnoses = defaultdict(list)

    for source in records:
        case = clean(source.get("CASE_NUM"))

        if not case:
            continue

        codes = list(dict.fromkeys(
            match.group().upper()
            for match in ICD_CODE.finditer(
                clean(source.get("CASE_DX"))
            )
        ))

        for code in codes:
            value = clean(icd_mapping.get(code))

            # If a more-specific source code has no direct PV, use its
            # immediate parent code when the final character is a digit.
            # Example: K08.89 falls back to K08.8.
            if not value and "." in code:
                prefix, suffix = code.rsplit(".", 1)

                if len(suffix) > 1 and suffix[-1].isdigit():
                    parent_code = f"{prefix}.{suffix[:-1]}"
                    value = clean(icd_mapping.get(parent_code))

            if not value:
                issues.add(("Unmapped ICD-10", code))
                continue

            if value not in diagnoses[case]:
                diagnoses[case].append(value)

    return diagnoses




import argparse
import json
import os
from collections import Counter
from pathlib import Path

from builders import build_master, build_stain_events, build_visits
from config import (
    API_DATE_FORMAT, API_IMPORT_DEFAULTS, API_TIME_FORMAT, BASE, ICD_MARKER,
    MASTER_FIELDS, MICRO, OUTPUT, PATH_DX, ORIGINAL_PATH_DX, REQUIRED_EDW,
    SOURCE_DEFAULT, VISIT_FIELDS
)
from helpers import clean
from hierarchy import build_hierarchy, validate_hierarchy
from io_utils import filter_output, read_source, write_csv
from mappings import load_mappings
from openspecimen_api import (
    OpenSpecimenApiError, OpenSpecimenBulkImporter
)
from transforms import clinical_diagnoses, translate_records
from validation import (
    filter_importable_rows, validate_participants
)

# ==================================================
# 10. MAIN PIPELINE
# ==================================================

def enabled_environment_value(value, name):
    """Parse an explicit true/false deployment environment setting."""
    if value is None or not value.strip():
        return False

    normalized = value.strip().casefold()

    if normalized in {"1", "true", "yes", "on"}:
        return True

    if normalized in {"0", "false", "no", "off"}:
        return False

    raise ValueError(
        f"{name} must be true or false when configured"
    )

def api_assignments(values, option_name):
    """Convert repeated OUTPUT=VALUE command-line options to a dictionary."""
    result = {}

    for value in values:
        output, separator, assigned_value = value.partition("=")

        if not separator or not output or not assigned_value:
            raise ValueError(
                f"{option_name} must use OUTPUT=VALUE: {value!r}"
            )

        result[output] = assigned_value

    return result


def import_outputs_via_api(args, files):
    """Upload selected CSV files and retain each OpenSpecimen job report."""
    object_type_overrides = api_assignments(
        args.api_object_type,
        "--api-object-type"
    )
    raw_params = api_assignments(
        args.api_object_params,
        "--api-object-params"
    )
    object_param_overrides = {}

    for output, raw_json in raw_params.items():
        try:
            value = json.loads(raw_json)
        except json.JSONDecodeError as error:
            raise ValueError(
                f"Invalid JSON for --api-object-params {output}: {error.msg}"
            ) from error

        if not isinstance(value, dict):
            raise ValueError(
                f"--api-object-params for {output} must be a JSON object"
            )

        object_param_overrides[output] = value

    unknown = (
        (set(object_type_overrides) | set(object_param_overrides))
        - set(files)
    )

    if unknown:
        raise ValueError(
            f"Unknown API output name(s): {sorted(unknown)}"
        )

    # Import dependent records in a predictable order even if command-line
    # options were supplied in a different order.
    import_order = ("master", "visit", "stain")
    selected_set = set(args.api_import)
    selected = [
        output
        for output in import_order
        if output in selected_set
    ]
    object_types = {
        name: API_IMPORT_DEFAULTS[name]["object_type"]
        for name in files
    }
    object_types.update(object_type_overrides)

    object_params = {
        name: dict(API_IMPORT_DEFAULTS[name]["object_params"])
        for name in files
    }

    for name, params in object_param_overrides.items():
        object_params[name].update(params)

    if args.api_cp_id:
        object_params["stain"]["cpId"] = args.api_cp_id

    missing_types = [name for name in selected if not object_types.get(name)]

    if missing_types:
        raise ValueError(
            "Missing --api-object-type for: "
            + ", ".join(missing_types)
        )

    if args.api_poll_seconds <= 0 or args.api_timeout_minutes <= 0:
        raise ValueError(
            "--api-poll-seconds and --api-timeout-minutes must be positive"
        )

    token = args.api_token

    if not token:
        token = OpenSpecimenBulkImporter.start_session(
            args.api_url,
            args.api_username,
            args.api_password,
            args.api_domain,
        )

    importer = OpenSpecimenBulkImporter(
        args.api_url,
        token,
        upload_path=args.api_upload_path,
    )

    # Authentication and authorization must succeed before any source-derived
    # CSV is uploaded to OpenSpecimen.
    print("OpenSpecimen API: verifying authentication and access")
    importer.verify_token()

    reports = OUTPUT / "api_reports"
    reports.mkdir(exist_ok=True)

    for output in selected:
        csv_path = OUTPUT / files[output]
        print(f"\nOpenSpecimen API: uploading {csv_path.name}")
        file_id = importer.upload_csv(csv_path)
        job_id = importer.create_job(
            file_id,
            object_types[output],
            args.api_import_type,
            API_DATE_FORMAT,
            API_TIME_FORMAT,
            object_params.get(output),
            args.api_atomic,
        )
        print(f"OpenSpecimen API: job {job_id} created")
        job = importer.wait_for_completion(
            job_id,
            args.api_poll_seconds,
            args.api_timeout_minutes * 60,
        )
        status = job.get("status", "UNKNOWN")
        report_path = reports / f"{output}_job_{job_id}_{status}.csv"
        importer.download_report(job_id, report_path)
        print(
            f"OpenSpecimen API: job {job_id} is {status}; "
            f"report saved to {report_path.relative_to(BASE)}"
        )

        if status != "COMPLETED":
            raise OpenSpecimenApiError(
                f"OpenSpecimen import job {job_id} ended with {status}"
            )


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--source",
        default=SOURCE_DEFAULT
    )

    parser.add_argument(
        "--delimiter",
        default="|"
    )

    parser.add_argument(
        "--encoding",
        default="utf-8-sig"
    )

    parser.add_argument(
        "--write-phi",
        action="store_true"
    )

    # API imports are deliberately opt-in.  The default pipeline continues
    # to generate CSV staging files only.
    parser.add_argument(
        "--api-import",
        action="append",
        choices=("master", "visit", "stain"),
        help="Upload one generated staging CSV to OpenSpecimen. Repeatable."
    )
    parser.add_argument(
        "--api-enabled",
        action="store_true",
        help=(
            "Enable automated OpenSpecimen import for this run. When used "
            "without --api-import, imports master, visit, and stain files."
        )
    )
    parser.add_argument(
        "--api-confirm",
        help=(
            "Required safety phrase for a real upload: "
            "UPLOAD_TO_OPENSPECIMEN."
        )
    )
    parser.add_argument(
        "--api-test-login",
        action="store_true",
        help=(
            "Create and verify a temporary OpenSpecimen session token, "
            "without uploading data."
        )
    )
    parser.add_argument(
        "--api-url",
        default=os.environ.get("OPENSPECIMEN_API_URL"),
        help="OpenSpecimen REST base URL ending in /rest/ng."
    )
    parser.add_argument(
        "--api-token",
        default=os.environ.get("OPENSPECIMEN_API_TOKEN"),
        help="OpenSpecimen API token; prefer OPENSPECIMEN_API_TOKEN."
    )
    parser.add_argument(
        "--api-username",
        default=os.environ.get("OPENSPECIMEN_USERNAME"),
        help="Login name; used only when an API token is not supplied."
    )
    parser.add_argument(
        "--api-password",
        default=os.environ.get("OPENSPECIMEN_PASSWORD"),
        help="Password; prefer OPENSPECIMEN_PASSWORD instead of this option."
    )
    parser.add_argument(
        "--api-domain",
        default=os.environ.get("OPENSPECIMEN_DOMAIN", "openspecimen"),
        help="OpenSpecimen authentication domain."
    )
    parser.add_argument(
        "--api-object-type",
        action="append",
        default=[],
        metavar="OUTPUT=SCHEMA",
        help=(
            "Override an Oral Pathology import schema. Example: "
            "stain=extensions"
        )
    )
    parser.add_argument(
        "--api-object-params",
        action="append",
        default=[],
        metavar="OUTPUT=JSON",
        help=(
            "Override OpenSpecimen objectParams JSON for one output. "
            "Example: stain={\"entityType\":\"SpecimenEvent\"}"
        )
    )
    parser.add_argument(
        "--api-import-type",
        choices=("CREATE", "UPDATE"),
        default="CREATE"
    )
    parser.add_argument(
        "--api-cp-id",
        type=int,
        default=os.environ.get("OPENSPECIMEN_CP_ID"),
        help=(
            "Optional Test/Production CP ID for the Slide Processing Event "
            "extension. Defaults to OPENSPECIMEN_CP_ID."
        )
    )
    parser.add_argument(
        "--api-upload-path",
        default=os.environ.get(
            "OPENSPECIMEN_API_UPLOAD_PATH",
            "import-jobs/input-file"
        ),
        help=(
            "Bulk-import upload path relative to /rest/ng. Defaults to "
            "import-jobs/input-file."
        )
    )
    parser.add_argument(
        "--api-atomic",
        action="store_true",
        help=(
            "Request an all-or-nothing import job. By default, "
            "OpenSpecimen reports invalid rows and imports valid rows."
        )
    )
    parser.add_argument(
        "--api-poll-seconds",
        type=int,
        default=5
    )
    parser.add_argument(
        "--api-timeout-minutes",
        type=int,
        default=60
    )

    args = parser.parse_args()

    try:
        api_enabled_by_environment = enabled_environment_value(
            os.environ.get("OPENSPECIMEN_API_ENABLED"),
            "OPENSPECIMEN_API_ENABLED"
        )
    except ValueError as error:
        parser.error(str(error))

    if api_enabled_by_environment:
        args.api_enabled = True

    if args.api_enabled and not args.api_import:
        args.api_import = list(API_IMPORT_DEFAULTS)

    if args.api_import and not args.write_phi:
        parser.error("--api-import requires --write-phi")

    if (
        args.api_import
        and not args.api_enabled
        and args.api_confirm != "UPLOAD_TO_OPENSPECIMEN"
    ):
        parser.error(
            "Real API imports require "
            "--api-confirm UPLOAD_TO_OPENSPECIMEN"
        )

    has_login = bool(args.api_username and args.api_password)

    if (args.api_import or args.api_test_login) and (
        not args.api_url
        or not (args.api_token or has_login)
    ):
        parser.error(
            "API access requires --api-url and either --api-token or "
            "--api-username plus --api-password"
        )

    if args.api_test_login:
        try:
            token = args.api_token

            if not token:
                token = OpenSpecimenBulkImporter.start_session(
                    args.api_url,
                    args.api_username,
                    args.api_password,
                    args.api_domain,
                )

            OpenSpecimenBulkImporter(
                args.api_url,
                token,
            ).verify_token()
        except OpenSpecimenApiError as error:
            parser.error(str(error))

        print("OpenSpecimen Test authentication and API access succeeded.")
        return

    source = Path(
        args.source
    )

    if not source.is_absolute():
        source = BASE / source

    records, headers = read_source(
        source,
        args.delimiter,
        args.encoding
    )

    mappings = load_mappings()

    required = (
        REQUIRED_EDW
        | set(mappings["fields"])
    )

    missing = required - set(headers)

    if missing:
        raise ValueError(
            f"Missing EDW columns: {sorted(missing)}"
        )

    issues = set()

    mapped = translate_records(
        records,
        mappings,
        issues
    )

    diagnoses = clinical_diagnoses(
        records,
        mappings["icd"],
        issues
    )

    visits, visit_lookup = build_visits(
        records,
        issues
    )

    hierarchy, source_index, hierarchy_issues = (
        build_hierarchy(records, mapped)
    )

    relationship_issues = validate_hierarchy(
        hierarchy
    )

    master = build_master(
        records,
        hierarchy,
        source_index,
        visit_lookup,
        diagnoses,
        mappings["types"],
        issues
    )

    stains, _ = build_stain_events(
        records,
        hierarchy,
        issues
    )

    (
        master,
        visits,
        stains,
        collection_date_exclusions,
        validation_records,
    ) = filter_importable_rows(
        master,
        visits,
        stains,
        records,
    )

    approved_count = len(stains)

    master, master_headers = filter_output(
        master,
        "master",
        MASTER_FIELDS,
        r"(Race|Clinical Diagnosis)#\d+"
    )

    participant_check = validate_participants(
        validation_records,
        master
    )

    visits, visit_headers = filter_output(
        visits,
        "visit",
        VISIT_FIELDS
    )

    stains, stain_headers = filter_output(
        stains,
        "stain",
        dynamic=r"Stain type#\d+"
    )

    counts = Counter(
        row["Specimen Level"]
        for row in hierarchy
    )

    issue_counts = Counter(
        category
        for category, _ in issues
    )

    summary = {
        "source_rows": len(records),
        "mapped_rows": len(mapped),
        "unique_visits": len(visits),
        "unique_specimens": len(hierarchy),
        "master_staging_rows": len(master),
        "master_output_columns": len(master_headers),
        "visit_import_rows": len(visits),
        "visit_import_columns": len(visit_headers),
        "slide_event_staging_rows": len(stains),
        "slides_with_approved_stains": approved_count,
        "slides_with_staining_method": sum(
            bool(row.get("Method"))
            for row in stains
        ),
        "source_unique_participants": (
            participant_check[
                "source_unique_participants"
            ]
        ),
        "master_unique_participants": (
            participant_check[
                "master_unique_participants"
            ]
        ),
        "participant_validation_issues": len(
            participant_check[
                "participant_validation_issues"
            ]
        ),
        "specimen_hierarchy_counts": dict(counts),
        "master_rows_with_microscopic_description": sum(
            bool(r.get(MICRO))
            for r in master
        ),
        "master_rows_with_anatomic_site": sum(
            bool(r.get("Anatomic Site"))
            for r in master
        ),
        "master_rows_with_collection_date": sum(
            bool(r.get("Collection Date"))
            for r in master
        ),
        "remaining_icd_markers_in_master": sum(
            bool(
                ICD_MARKER.search(
                    clean(r.get(MICRO))
                )
            )
            for r in master
        ),
        "master_rows_with_original_pathologic_diagnosis": sum(
            bool(r.get(ORIGINAL_PATH_DX))
            for r in master
        ),
        "collection_date_exclusions": len(
            collection_date_exclusions
        ),
        "review_issues_by_category": dict(
            issue_counts
        ),
        "hierarchy_generation_issues": len(
            hierarchy_issues
        ),
        "hierarchy_relationship_issues": len(
            relationship_issues
        ),
        "import_ready": False
    }

    # Internal summary only.
    with open(
        OUTPUT / "summary.json",
        "w",
        encoding="utf-8"
    ) as file:
        json.dump(
            summary,
            file,
            indent=2
        )

    print("=" * 45)
    print("ORAL PATHOLOGY DATA TRANSLATION")
    print("=" * 45)
    print("EDW records:", len(records))
    print("EDW columns:", len(headers))

    for name, mapping in mappings.items():
        print(
            f"{name.capitalize()} mappings: {len(mapping)}"
        )

    print("\nParticipant reconciliation:")
    print(
        "Unique EDW participants:",
        summary["source_unique_participants"]
    )
    print(
        "Unique Master participants:",
        summary["master_unique_participants"]
    )
    print(
        "Participant validation issues:",
        summary["participant_validation_issues"]
    )

    print("\nTranslation completed!")
    print("Mapped rows:", len(mapped))
    print("Unique visits:", len(visits))
    print("Specimen hierarchy records:", len(hierarchy))
    print("Master staging rows:", len(master))
    print("Master output columns:", len(master_headers))
    print("Visit output columns:", len(visit_headers))
    print(
        "Excluded from import (missing collection date or parent):",
        len(collection_date_exclusions)
    )

    print("\nSpecimen hierarchy:")
    for level in (
        "Fresh Tissue",
        "Fixed Tissue Block",
        "Slide Parent",
        "Slide Aliquot"
    ):
        print(
            f"- {level}: {counts[level]}"
        )

    print("\nMaster field population:")
    print(
        "Microscopic Description:",
        summary[
            "master_rows_with_microscopic_description"
        ]
    )
    print(
        "Anatomic Site:",
        summary[
            "master_rows_with_anatomic_site"
        ]
    )
    print(
        "Collection Date:",
        summary[
            "master_rows_with_collection_date"
        ]
    )
    print(
        "Remaining ICD markers:",
        summary[
            "remaining_icd_markers_in_master"
        ]
    )

    print("\nSlide Processing Events:")
    print(
        "Event staging rows:",
        len(stains)
    )
    print(
        "Slides with approved stains:",
        approved_count
    )
    print(
        "Slides with staining method:",
        summary["slides_with_staining_method"]
    )

    print("\nReview issues:")
    for category, count in sorted(
        issue_counts.items()
    ):
        print(
            f"- {category}: {count}"
        )

    print(
        "\nHierarchy issues:",
        len(hierarchy_issues)
    )
    print(
        "Relationship issues:",
        len(relationship_issues)
    )

    if args.write_phi:
        preview_headers = list(dict.fromkeys(
            key
            for row in mapped
            for key in row
        ))

        files = {
            "translation_preview.csv": (
                mapped,
                preview_headers
            ),
            "master_specimen_import_STAGING.csv": (
                master,
                master_headers
            ),
            "visit_import_STAGING.csv": (
                visits,
                visit_headers
            ),
            "slide_processing_event_STAGING.csv": (
                stains,
                stain_headers
            ),
            "specimen_hierarchy_review.csv": (
                [
                    {
                        k: v
                        for k, v in row.items()
                        if not k.startswith("_")
                    }
                    for row in hierarchy
                ],
                [
                    "Case Number",
                    "Specimen Label",
                    "Specimen Level",
                    "Lineage",
                    "Parent Specimen Label"
                ]
            ),
            "review_issues.csv": (
                [
                    {
                        "category": category,
                        "source_value": value
                    }
                    for category, value in sorted(
                        issues
                    )
                ],
                [
                    "category",
                    "source_value"
                ]
            ),
            "participant_validation_issues.csv": (
                [
                    {"issue": value}
                    for value in participant_check[
                        "participant_validation_issues"
                    ]
                ],
                ["issue"]
            ),
            "excluded_missing_collection_date.csv": (
                collection_date_exclusions,
                [
                    "Specimen Label",
                    "Parent Specimen Label",
                    "Visit Name",
                    "Exclusion Reason",
                ]
            )
        }

        for filename, (rows, columns) in files.items():
            write_csv(
                OUTPUT / filename,
                rows,
                columns
            )

        if args.api_import:
            api_files = {
                "master": "master_specimen_import_STAGING.csv",
                "visit": "visit_import_STAGING.csv",
                "stain": "slide_processing_event_STAGING.csv",
            }
            import_outputs_via_api(args, api_files)

        print(
            "\nCSV staging files generated in output/"
        )
        print(
            "Encoding: UTF-8 without BOM"
        )
        print(
            "Format: Comma Separated Values (.csv)"
        )

    else:
        print(
            "\nSummary only. "
            "No patient-level CSVs written."
        )

    print("\nREFACTORED ETL COMPLETED")


if __name__ == "__main__":
    main()


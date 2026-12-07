# Oral Pathology ETL for OpenSpecimen

The Oral Pathology ETL transforms Oral Pathology EDW extracts into validated
OpenSpecimen bulk-import files. It produces Master Specimen, Visit, and Slide
Processing Event staging CSVs, together with traceability and data-quality
review reports.

## Purpose

This project supports repeatable ingestion of Oral Pathology data into
OpenSpecimen while preserving source traceability and preventing incomplete
specimen records from being imported.

The ETL:

- Reads the approved Oral Pathology EDW data.
- Cleans and translates demographics, race, ethnicity, ICD-10 diagnoses,
  anatomic site, laterality, microscopic description, and stain information.
- Builds the Fresh Tissue → Fixed Tissue Block → Slide Parent → Slide Aliquot
  hierarchy.
- Creates OpenSpecimen-ready CSV staging files.
- Produces review reports for missing, invalid, conflicting, or unmapped data.
- Submits staging files through the OpenSpecimen Bulk Import API.

## Project Structure

| Location | Purpose |
| --- | --- |
| `main.py` | Command-line entry point for the ETL and API import. |
| `config.py` | Project paths, source requirements, template configuration, and API defaults. |
| `transforms.py` | Field cleanup and translation rules. |
| `hierarchy.py` | Specimen-label and parent-child hierarchy generation. |
| `builders.py` | Master Specimen, Visit, and Slide Processing Event row construction. |
| `validation.py` | Participant, hierarchy, and import-eligibility validation. |
| `mappings/` | Approved field, demographic, ICD-10, and specimen-type mappings. |
| `templates/` | OpenSpecimen CSV templates used to control output headers. |
| `input/` | Protected incoming EDW extract location. |
| `output/` | Protected generated staging files, review files, and API reports. |

## Processing Rules

The ETL applies the following high-level rules:

| Area | Behavior |
| --- | --- |
| Race and ethnicity | Converts source values to approved OpenSpecimen permissible values. Recognized race-family variants map to the appropriate approved value. |
| Clinical diagnosis | Translates source `CASE_DX` ICD-10 codes to OpenSpecimen Clinical Diagnosis values. |
| Original pathological diagnosis | Preserves the source diagnosis text after the site prefix in `FINAL_DX_COMMENT`. |
| Standardized pathological diagnosis | Remains blank pending a separately approved standardization workflow. |
| Microscopic description | Removes ICD-10 suffixes and diagnosis/site prefixes. |
| Anatomic site and laterality | Preserves `TISSUE_SITE`; derives laterality only when explicit or unambiguous from universal tooth numbering. |
| Stain type and method | Extracts the stain type and any method following `by` from `TASK_NAME`. |
| Collection date | Produces the required `MM-dd-yyyy HH:mm` format. Specimens without a Collection Date are excluded from import. |

## Output Files

Run output is written to the protected `output/` directory.

| File | Purpose |
| --- | --- |
| `master_specimen_import_STAGING.csv` | Participants, visits, specimens, hierarchy, and specimen-level custom-form data. |
| `visit_import_STAGING.csv` | Visit-level data and visit extension values. |
| `slide_processing_event_STAGING.csv` | Slide stain type and method processing-event values. |
| `review_issues.csv` | Missing, invalid, conflicting, or unmapped source values requiring review. |
| `excluded_missing_collection_date.csv` | Specimens excluded because Collection Date was unavailable, plus any dependent exclusions. |
| `participant_validation_issues.csv` | Participant and ownership reconciliation exceptions. |
| `specimen_hierarchy_review.csv` | Generated specimen labels and parent-child relationships. |
| `summary.json` | Run counts and validation summary. |
| `api_reports/` | OpenSpecimen import-job reports when API import is enabled. |

## Requirements

- Python 3.9 or later
- Access to the protected Oral Pathology source-data location

Install dependencies in an isolated environment:

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

## Generate Staging Files

From the project directory:

```bash
python3 main.py --write-phi
```

To use a different EDW extract:

```bash
python3 main.py --source /protected/path/Oral_Pathology_EDW.xlsx --write-phi
```

Review `review_issues.csv`, `excluded_missing_collection_date.csv`, and
`summary.json` before any OpenSpecimen import.

## OpenSpecimen Bulk Import API

API import is disabled by default for local and validation runs. For Keyhole
automation, set `OPENSPECIMEN_API_ENABLED=true` in the protected job
environment. That setting automatically selects the Master Specimen, Visit,
and Slide Processing Event imports for the run. Use a dedicated OpenSpecimen
service user or service token; never use a personal account for automated
imports.

Configure protected Keyhole job environment variables. `.env.example` lists
the required variable names, but the ETL does not load a `.env` file itself.
Keyhole or the deployment platform must inject the secrets into the job
environment. For the standard service-user workflow, the ETL sends a session
request at the start of each run, receives a short-lived token, and uses that
token only for the remaining requests in that run.

| ETL output | OpenSpecimen `objectType` | Additional parameters |
| --- | --- | --- |
| Master Specimen | `masterSpecimen` | None |
| Visit | `visit` | None |
| Slide Processing Event | `extensions` | `entityType=SpecimenEvent`, `formName=slide_processing_event` |

The default upload path is `import-jobs/input-file`. Override it only if the
deployed OpenSpecimen version requires a different documented path.

### Read-Only API Test

This confirms authenticated access without uploading data:

```bash
python3 main.py --api-test-login
```

The ETL also verifies authentication and authorization immediately before a
real import. If that check fails, it uploads no CSV files.

### Automated Keyhole Import

Set the following values in the protected Keyhole job environment:

```text
OPENSPECIMEN_API_ENABLED=true
OPENSPECIMEN_API_URL=<test-or-production-rest-ng-url>
OPENSPECIMEN_USERNAME=<dedicated-service-user>
OPENSPECIMEN_PASSWORD=<protected-secret>
OPENSPECIMEN_DOMAIN=openspecimen
```

Then the scheduled job runs:

```bash
python3 main.py --write-phi
```

When multiple outputs are selected, the ETL imports them in this order:
Master Specimen, Visit, then Slide Processing Event. Every import-job report
is saved under `output/api_reports/`.

Start with a small representative Test subset, inspect the OpenSpecimen job
report, and validate imported records before a full Test import or production
deployment.

For a one-time interactive import outside Keyhole, use `--api-enabled` or the
explicit `--api-import` options with
`--api-confirm UPLOAD_TO_OPENSPECIMEN`.

## Keyhole Deployment Checklist

- Deploy the repository to a restricted directory owned by the ETL service
  account.
- Install dependencies using `requirements.txt`.
- Configure protected folders for incoming files, archives, output, logs, and
  failed API reports.
- Inject the OpenSpecimen Test credentials through the Keyhole secrets or job
  environment.
- Run the read-only API test successfully.
- Run and validate a small representative Test import.
- Establish scheduling and source-file archival only after Test validation.

## Security and Data Handling

This repository must not contain protected source data, generated import
files, API tokens, passwords, or populated environment files. The included
`.gitignore` excludes protected inputs, outputs, Python cache files, and local
secret configuration files.

Before committing changes, verify the files selected for commit and do not
force-add ignored content.

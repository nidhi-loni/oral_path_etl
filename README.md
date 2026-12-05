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
- Optionally submits staging files through the OpenSpecimen Bulk Import API.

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

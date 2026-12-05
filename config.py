from pathlib import Path
import re

# ==================================================
# 1. CONFIGURATION
# ==================================================

BASE = Path(__file__).resolve().parent
INPUT = BASE / "input"
OUTPUT = BASE / "output"
MAPPINGS = BASE / "mappings"
TEMPLATES = BASE / "templates"

OUTPUT.mkdir(exist_ok=True)

CP = "Oral Pathology Biobank"
EVENT_LABEL = "Case"
MRN_SITE = "University Hospital"

DEFAULT_RACE_ETHNICITY = "Not Reported"
DEFAULT_GENDER = "Not Specified"

SLIDE_PARENT_SUFFIX = "SLD1"

MICRO = "Oral Pathology Specimen Details#Microscopic Description"
PATH_DX = (
    "Oral Pathology Specimen Details#"
    "Pathological Diagnosis"
)
ORIGINAL_PATH_DX = (
    "Oral Pathology Specimen Details#"
    "Original Pathological Diagnosis"
)

SOURCE_DEFAULT = "input/Oral Pathology Full Dataset V2.xlsx"

MAPPING_FILES = {
    "fields": (
        "field_mapping.csv",
        ["edw_field", "os_field"]
    ),
    "race": (
        "race_mapping.csv",
        ["edw_value", "os_value"]
    ),
    "ethnicity": (
        "ethnicity_mapping.csv",
        ["edw_value", "os_value"]
    ),
    "icd": (
        "icd10_mapping.csv",
        ["Concept Code", "Clinical_Diagnosis"]
    ),
    "types": (
        "specimen_type_mapping.csv",
        ["specimen_level", "os_class", "os_type", "lineage", "status"]
    ),
}

TEMPLATE_FILES = {
    "master": "masterSpecimen.csv",
    "visit": "visit.csv",
    "stain": "slide_processing_event_SpecimenEvent.csv"
}

# OpenSpecimen Bulk Import defaults for the Oral Pathology ETL.  Credentials,
# server URL, CP ID, and any server-version-specific upload path remain in the
# runtime environment rather than this repository.
API_IMPORT_DEFAULTS = {
    "master": {
        "object_type": "masterSpecimen",
        "object_params": {},
    },
    "visit": {
        "object_type": "visit",
        "object_params": {},
    },
    "stain": {
        "object_type": "extensions",
        "object_params": {
            "entityType": "SpecimenEvent",
            "formName": "slide_processing_event",
        },
    },
}

API_DATE_FORMAT = "MM-dd-yyyy"
API_TIME_FORMAT = "HH:mm"

MASTER_FIELDS = {
    "CP Short Title",
    "PPID",
    "Registration Date",
    "First Name",
    "Last Name",
    "Middle Name",
    "Date Of Birth",
    "Gender",
    "Ethnicity#1",
    "PMI#1#Site Name",
    "PMI#1#MRN",
    "Visit Name",
    "Event Label",
    "Visit Date",
    "Specimen Label",
    "Class",
    "Type",
    "Lineage",
    "Parent Specimen Label",
    "Anatomic Site",
    "Laterality",
    "Collection Date",
    MICRO,
    PATH_DX,
    ORIGINAL_PATH_DX
}

VISIT_FIELDS = {
    "CP Short Title",
    "Name",
    "Oral Path Visit Ext#ZIP Code"
}

REQUIRED_EDW = {
    "PAT_ID",
    "CASE_NUM",
    "SPECIMEN_ID",
    "BLOCK_NAME",
    "SLIDE_NAME",
    "SPEC_DTM_COLLECTED",
    "TISSUE_SITE",
    "MICROSCOPIC_DESC_COMMENT",
    "FINAL_DX_COMMENT",
    "ETHNIC_GROUP",
    "FIRST_RACE",
    "SECOND_RACE",
    "THIRD_RACE",
    "ZIP",
    "TASK_NAME",
    "CASE_DX"
}

PARTICIPANT_FIELDS = {
    "PAT_FIRST_NAME": "First Name",
    "PAT_LAST_NAME": "Last Name",
    "PAT_MIDDLE_NAME": "Middle Name",
    "BIRTH_DATE": "Date Of Birth",
    "PATIENT_SEX": "Gender",
    "PAT_MRN_ID": "PMI#1#MRN"
}

DATE_FORMATS = [
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%Y-%m-%d",
    "%m/%d/%Y %H:%M:%S",
    "%m/%d/%Y %H:%M",
    "%m/%d/%Y",
    "%m-%d-%Y %H:%M:%S",
    "%m-%d-%Y"
]

ICD_MARKER = re.compile(
    r"\bICD\s*[- ]?\s*10\s*[:;：；]\s*",
    re.IGNORECASE
)

ICD_CODE = re.compile(
    r"(?<![A-Z0-9])[A-Z][0-9][0-9AB]"
    r"(?:\.[A-Z0-9]{1,4})?(?![A-Z0-9])",
    re.IGNORECASE
)




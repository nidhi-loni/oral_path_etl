import csv
import re
from pathlib import Path

from openpyxl import load_workbook

from config import TEMPLATES, TEMPLATE_FILES
from helpers import clean

def read_csv(
    path,
    required=None,
    delimiter=",",
    encoding="utf-8-sig"
):
    with open(path, encoding=encoding, newline="") as file:
        reader = csv.DictReader(file, delimiter=delimiter)

        headers = [
            h.strip()
            for h in (reader.fieldnames or [])
        ]

        if (
            not headers
            or not all(headers)
            or len(headers) != len(set(headers))
        ):
            raise ValueError(f"Invalid headers: {path}")

        if required:
            missing = set(required) - set(headers)

            if missing:
                raise ValueError(
                    f"{path} missing columns: {sorted(missing)}"
                )

        reader.fieldnames = headers

        rows = [
            row
            for row in reader
            if any(clean(v) for v in row.values())
        ]

    return rows, headers


def read_source(
    path,
    delimiter="|",
    encoding="utf-8-sig"
):
    path = Path(path)

    if path.suffix.lower() == ".xlsx":
        workbook = load_workbook(
            path,
            read_only=True,
            data_only=True
        )

        try:
            rows = workbook.active.iter_rows(values_only=True)
            headers = [clean(v) for v in next(rows)]

            data = [
                dict(zip(headers, row))
                for row in rows
                if (
                    any(v is not None for v in row)
                    and not all(
                        clean(value) == header
                        for header, value in zip(headers, row)
                    )
                )
            ]

        finally:
            workbook.close()

    elif path.suffix.lower() in (".csv", ".txt"):
        separator = (
            delimiter
            if path.suffix.lower() == ".txt"
            else ","
        )

        data, headers = read_csv(
            path,
            delimiter=separator,
            encoding=encoding
        )

    else:
        raise ValueError(
            f"Unsupported source format: {path.suffix}"
        )

    if (
        not headers
        or not all(headers)
        or len(headers) != len(set(headers))
    ):
        raise ValueError("Duplicate or empty EDW headers")

    return data, headers


# ==================================================
# 3. MAPPING AND TEMPLATE HELPERS
# ==================================================

def load_mappings():
    loaded = {}

    for name, (filename, columns) in MAPPING_FILES.items():
        rows, _ = read_csv(
            MAPPINGS / filename,
            required=columns
        )
        loaded[name] = rows

    def keyed(rows, fields, casefold=False):
        result = {}

        for row in rows:
            key = tuple(clean(row[f]) for f in fields)

            if casefold:
                key = tuple(v.casefold() for v in key)

            if not any(key):
                continue

            key = key[0] if len(key) == 1 else key

            if key in result:
                raise ValueError(
                    f"Duplicate mapping: {key}"
                )

            result[key] = row

        return result

    def pv_lookup(rows, attribute):
        if any(
            clean(row["Attribute"]) != attribute
            for row in rows
        ):
            raise ValueError(
                f"Unexpected PV attribute in {attribute} list"
            )

        result = {}

        for row in rows:
            value = clean(row["Value"])
            key = pv_key(value)

            if not key:
                continue

            if key in result:
                raise ValueError(
                    f"Duplicate PV value: {value}"
                )

            result[key] = value

        return result

    def icd_lookup(rows):
        result = {}

        for row in rows:
            code = clean(row["Concept Code"]).upper()
            diagnosis = clean(row["Clinical_Diagnosis"])

            if not code or code == "NULL" or not diagnosis:
                continue

            if code in result and result[code] != diagnosis:
                raise ValueError(
                    f"Conflicting ICD-10 mapping: {code}"
                )

            result[code] = diagnosis

        return result

    return {
        "fields": keyed(
            loaded["fields"],
            ["edw_field"]
        ),
        "race": keyed(
            loaded["race"],
            ["edw_value"]
        ),
        "ethnicity": keyed(
            loaded["ethnicity"],
            ["edw_value"]
        ),
        "icd": icd_lookup(loaded["icd"]),
        "types": keyed(
            loaded["types"],
            ["specimen_level"]
        )
    }


def template_headers(name):
    path = TEMPLATES / TEMPLATE_FILES[name]

    with open(
        path,
        encoding="utf-8-sig",
        newline=""
    ) as file:
        headers = [
            h.strip()
            for h in next(csv.reader(file), [])
        ]

    if (
        not headers
        or not all(headers)
        or len(headers) != len(set(headers))
    ):
        raise ValueError(
            f"Invalid template: {path}"
        )

    return headers


def numbered_sort(column):
    prefix, number = column.rsplit("#", 1)
    return prefix, int(number)


def filter_output(
    rows,
    template,
    allowed=None,
    dynamic=None
):
    template_columns = template_headers(template)

    if allowed is not None:
        missing = set(allowed) - set(template_columns)

        if missing:
            raise ValueError(
                f"{template} template missing: {sorted(missing)}"
            )

        headers = [
            h for h in template_columns
            if h in allowed
        ]
    else:
        headers = list(template_columns)

    if dynamic:
        extra = {
            key
            for row in rows
            for key in row
            if re.fullmatch(dynamic, key)
        }

        headers += sorted(
            extra - set(headers),
            key=numbered_sort
        )

    # Keep generated files compact without changing their source templates.
    # A column stays only when at least one output row has a value in it.
    headers = [
        header
        for header in headers
        if any(clean(row.get(header)) for row in rows)
    ]

    return [
        {
            h: row.get(h, "")
            for h in headers
        }
        for row in rows
    ], headers


def write_csv(path, rows, headers):
    """
    Write standard comma-separated CSV.

    UTF-8 without BOM prevents unwanted
    characters before the first header.
    """

    if Path(path).suffix.lower() != ".csv":
        raise ValueError(
            "Output must be a .csv file"
        )

    with open(
        path,
        "w",
        encoding="utf-8",
        newline=""
    ) as file:
        writer = csv.DictWriter(
            file,
            fieldnames=headers,
            delimiter=",",
            quoting=csv.QUOTE_MINIMAL,
            extrasaction="raise"
        )

        writer.writeheader()
        writer.writerows(rows)


def unique(
    values,
    category,
    identifier,
    issues
):
    distinct = {
        clean(v)
        for v in values
        if clean(v)
    }

    if len(distinct) > 1:
        issues.add((category, identifier))
        return ""

    return next(iter(distinct)) if distinct else ""




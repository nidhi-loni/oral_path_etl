from config import MAPPINGS, MAPPING_FILES
from helpers import clean, pv_key
from io_utils import read_csv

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


# ==================================================
# 4. VALUE TRANSLATIONS
# ==================================================

def translate_pv(
    value,
    mapping,
    category,
    issues,
    default=""
):
    """
    Missing source -> supplied default.

    Nonblank unmapped source -> review issue,
    without inventing a mapping.
    """

    source = clean(value)

    if not source:
        return default

    rule = mapping.get(source)

    translated = (
        clean(rule.get("os_value"))
        if rule else ""
    )

    if not translated:
        issues.add((category, source))

    return translated




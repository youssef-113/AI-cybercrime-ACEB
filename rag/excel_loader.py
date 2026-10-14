import json
import re
from pathlib import Path

import pandas as pd


# ============================================================
# 1. PATH CONFIGURATION
# ============================================================

BASE_DIR = Path(__file__).resolve().parent

EXCEL_DIR = BASE_DIR / "data" / "law" / "excel"

OUTPUT_PATH = BASE_DIR / "data" / "law" / "articles_generated.json"


# ============================================================
# 2. COLUMN MAPPING
# ============================================================

COLUMN_MAPPING = {
    "رقم المادة": "article_number",
    "عنوان المادة": "title_ar",
    "نص المادة": "text_ar",
    "تاريخ الإصدار": "issue_date",
    "رقم القانون": "law",
}

REQUIRED_COLUMNS = set(COLUMN_MAPPING.keys())


# ============================================================
# 3. CRIME TYPE MAPPING
# ============================================================

CRIME_TYPE_MAPPING = {
    "الاحتيال_والنصب": "fraud",
    "سرقة_الهوية": "identity_theft",
}


def get_crime_type(file_path: Path) -> str:
    """
    Extract crime type from Excel filename.

    Example:
        175_الاحتيال_والنصب.xlsx -> fraud
    """

    filename = file_path.stem

    for arabic_name, crime_type in CRIME_TYPE_MAPPING.items():
        if arabic_name in filename:
            return crime_type

    raise ValueError(
        f"Unknown crime type in filename: {file_path.name}"
    )


# ============================================================
# 4. DATA NORMALIZATION
# ============================================================

def normalize_text(value) -> str:
    """
    Convert a cell value into a clean string.
    """

    if pd.isna(value):
        return ""

    return str(value).strip()


def normalize_article_number(value) -> str:
    """
    Normalize legal article numbers.

    Examples:
        المادة 1         -> 1
        المادة 25        -> 25
        المادة 226 مكرر   -> 226 مكرر
        المادة 226 مكرر أ -> 226 مكرر أ
    """

    text = normalize_text(value)

    match = re.fullmatch(
        r"(?:المادة\s*)?(\d+)(?:\s+(مكرر)(?:\s+([أإآابجدهـ]))?)?",
        text
    )

    if not match:
        raise ValueError(
            f"Invalid article number: {value}"
        )

    number = match.group(1)
    repeated = match.group(2)
    suffix = match.group(3)

    result = number

    if repeated:
        result += " مكرر"

    if suffix:
        result += f" {suffix}"

    return result

def normalize_law(value) -> tuple[str, str]:
    """
    Convert:
        151 لسنة 2020 -> ("151", "2020")
        175 لسنة 2018 -> ("175", "2018")
        58 لسنة 1937  -> ("58", "1937")
    """

    text = normalize_text(value)

    match = re.fullmatch(
        r"(\d+)\s+لسنة\s+(\d{4})",
        text
    )

    if not match:
        raise ValueError(
            f"Invalid law format: {value}"
        )

    law_number = match.group(1)
    law_year = match.group(2)

    return law_number, law_year


# ============================================================
# 5. READ EXCEL FILE
# ============================================================

def load_excel(file_path: Path) -> list[dict]:
    """
    Read one Excel file and return normalized articles.
    """

    df = pd.read_excel(
        file_path,
        header=3,
        dtype=str
    )

    df.columns = df.columns.str.strip()

    missing_columns = REQUIRED_COLUMNS - set(df.columns)

    if missing_columns:
        raise ValueError(
            f"Missing columns in {file_path.name}: "
            f"{missing_columns}"
        )

    df = df.rename(columns=COLUMN_MAPPING)

    articles = []

    crime_type = get_crime_type(file_path)

    for row_index, row in df.iterrows():

        article_number_raw = normalize_text(
            row["article_number"]
        )

        text_ar = normalize_text(
            row["text_ar"]
        )

        law_raw = normalize_text(
            row["law"]
        )

        # Skip completely empty rows
        if not any(
            normalize_text(row[column])
            for column in COLUMN_MAPPING.values()
        ):
            continue

        # Validate required fields
        if not article_number_raw or not text_ar or not law_raw:
            raise ValueError(
                f"Missing required data in "
                f"{file_path.name}, Excel row {row_index + 5}"
            )

        article_number = normalize_article_number(
            article_number_raw
        )

        law_number, law_year = normalize_law(
            law_raw
        )

        article_id = (
            f"law{law_number}_{law_year}_art{article_number}"
        )

        article = {
            "article_id": article_id,
            "article_number": article_number,
            "law": f"Law {law_number}/{law_year}",
            "law_number": law_number,
            "law_year": law_year,
            "title_ar": normalize_text(row["title_ar"]),
            "text_ar": text_ar,
            "text": text_ar,
            "issue_date": normalize_text(row["issue_date"]),
            "summary": normalize_text(row["title_ar"]),
            "crime_types": [crime_type],
            "source_files": [file_path.name],
        }

        articles.append(article)

    return articles


# ============================================================
# 6. DEDUPLICATION
# ============================================================

def normalize_comparison_text(text: str) -> str:
    """
    Normalize whitespace before comparing legal texts.
    """

    return " ".join(text.split())


def deduplicate_articles(articles: list[dict]) -> list[dict]:
    """
    Merge identical articles and preserve conflicting versions.
    """

    unique_articles = {}
    conflicts = []

    for article in articles:

        article_id = article["article_id"]

        if article_id not in unique_articles:
            unique_articles[article_id] = [article]
            continue

        versions = unique_articles[article_id]

        matched_version = None

        for existing in versions:

            existing_text = normalize_comparison_text(
                existing["text_ar"]
            )

            new_text = normalize_comparison_text(
                article["text_ar"]
            )

            if existing_text == new_text:
                matched_version = existing
                break

        if matched_version is not None:

            for crime_type in article["crime_types"]:
                if crime_type not in matched_version["crime_types"]:
                    matched_version["crime_types"].append(crime_type)

            for source_file in article["source_files"]:
                if source_file not in matched_version["source_files"]:
                    matched_version["source_files"].append(source_file)

        else:

            article["conflict_status"] = "needs_review"

            for existing in versions:
                existing["conflict_status"] = "needs_review"

            versions.append(article)

            conflicts.append({
                "article_id": article_id,
                "source_files": [
                    version["source_files"]
                    for version in versions
                ]
            })

    result = []

    for article_id, versions in unique_articles.items():

        if len(versions) == 1:
            result.append(versions[0])
            continue

        for version_number, article in enumerate(versions, start=1):

            article["article_id"] = (
                f"{article_id}_version{version_number}"
            )

            article["canonical_article_id"] = article_id

            result.append(article)

    print(f"\nConflicting article IDs: {len(set(c['article_id'] for c in conflicts))}")

    return result

# ============================================================
# 7. PROCESS ALL EXCEL FILES
# ============================================================

def process_excel_files() -> list[dict]:
    """
    Read all Excel files, validate and deduplicate articles.
    """

    excel_files = sorted(
        EXCEL_DIR.glob("*.xlsx")
    )

    if not excel_files:
        raise FileNotFoundError(
            f"No Excel files found in: {EXCEL_DIR}"
        )

    print(f"Found {len(excel_files)} Excel files")

    all_articles = []

    for file_path in excel_files:

        articles = load_excel(file_path)

        all_articles.extend(articles)

        print(
            f"Loaded {len(articles)} articles "
            f"from {file_path.name}"
        )

    print(f"\nTotal articles before deduplication: {len(all_articles)}")

    unique_articles = deduplicate_articles(
        all_articles
    )

    print(
        f"Total articles after deduplication: "
        f"{len(unique_articles)}"
    )

    return unique_articles


# ============================================================
# 8. EXPORT TO JSON
# ============================================================

def export_to_json(
    articles: list[dict],
    output_path: Path = OUTPUT_PATH
):
    """
    Export normalized articles to JSON.
    """

    output_path.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    with open(
        output_path,
        "w",
        encoding="utf-8"
    ) as file:

        json.dump(
            articles,
            file,
            ensure_ascii=False,
            indent=2
        )

    print(f"\nJSON saved to: {output_path}")


# ============================================================
# 9. MAIN
# ============================================================

if __name__ == "__main__":

    articles = process_excel_files()

    export_to_json(articles)

    print("\nExcel to JSON conversion completed successfully.")
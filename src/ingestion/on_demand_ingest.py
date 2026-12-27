"""
On-Demand Dynamic Data Ingestion Module.
Allows Flask Web UI to dynamically fetch and cache any movie
searched by the user on the fly (Fast-Path Serving + Slow-Path Bronze Append).
"""

import os
import csv
import threading
from typing import Dict, Optional, Set

try:
    from .tmdb_client import get_tmdb, sanitize_log_message
    from .bronze_schema import COLUMNS, build_bronze_rows
    from .delta_bronze import merge_bronze_rows_to_delta
except ImportError:
    from tmdb_client import get_tmdb, sanitize_log_message
    from bronze_schema import COLUMNS, build_bronze_rows
    try:
        from delta_bronze import merge_bronze_rows_to_delta
    except ImportError:
        merge_bronze_rows_to_delta = None

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
PIPELINE_SRC = os.path.join(PROJECT_ROOT, "src", "pipeline")
import sys as _sys
if PIPELINE_SRC not in _sys.path:
    _sys.path.insert(0, PIPELINE_SRC)
from pipeline_lock import PipelineLockBusyError, acquire_pipeline_lock, default_lock_path

RAW_DATA_DIR = os.getenv("BRONZE_DIR", os.path.join(PROJECT_ROOT, "data", "raw"))
MOVIES_CSV = os.path.join(RAW_DATA_DIR, "movies_metadata.csv")

# Fast-Path network bounds (keep serving requests responsive)
FAST_PATH_TIMEOUT_SECONDS = 5.0
FAST_PATH_RETRIES = 1

_lock = threading.Lock()
_known_ids: Set[str] = set()
_known_media_types: Dict[str, str] = {}


def is_bronze_mounted() -> bool:
    """
    Returns True if the Bronze storage directory is present and contains an
    existing non-empty movies_metadata.csv (prevents writing orphan 1-row CSVs
    inside containers without ./data/raw mounted).
    """
    return os.path.isfile(MOVIES_CSV) and os.path.getsize(MOVIES_CSV) > 0


def _init_known_ids():
    global _known_ids, _known_media_types
    if os.path.exists(MOVIES_CSV):
        try:
            with open(MOVIES_CSV, "r", encoding="utf-8") as f:
                reader = csv.DictReader(f)
                ids = set()
                mt_map: Dict[str, str] = {}
                for row in reader:
                    rid = str(row.get("id", "")).strip()
                    if rid:
                        ids.add(rid)
                        mt = str(row.get("media_type", "")).strip().lower()
                        if mt:
                            mt_map[rid] = mt
                _known_ids = ids
                _known_media_types = mt_map
        except Exception as e:
            print(f"[On-Demand] Warning: Could not preload existing IDs: {e}")
            _known_ids = set()
            _known_media_types = {}


_init_known_ids()


def append_dict_to_csv(filepath: str, data_dict: Dict, table_name: str):
    """Appends a single dictionary record to a CSV file with strict schema validation."""
    os.makedirs(os.path.dirname(filepath), exist_ok=True)
    expected_header = COLUMNS[table_name]
    file_exists = os.path.exists(filepath) and os.path.getsize(filepath) > 0

    if file_exists:
        with open(filepath, "r", encoding="utf-8") as f:
            reader = csv.reader(f)
            existing_header = next(reader, None)
            if existing_header:
                existing_header = [h.strip() for h in existing_header if h.strip()]
        if existing_header and existing_header != expected_header:
            raise ValueError(
                f"Schema mismatch in {os.path.basename(filepath)}: "
                f"existing={existing_header} vs expected={expected_header}."
            )

    with open(filepath, "a", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=expected_header)
        if not file_exists:
            writer.writeheader()
        writer.writerow(data_dict)


def fetch_and_cache_movie_on_demand(
    query: str,
    timeout: float = FAST_PATH_TIMEOUT_SECONDS,
    retries: int = FAST_PATH_RETRIES,
) -> Optional[Dict]:
    """
    Dynamically searches TMDb for a query string, fetches its metadata and reviews,
    appends it to raw Bronze layer storage (all 6 tables), and returns details for Fast-Path serving.
    """
    print(f"[On-Demand Ingestion] Searching TMDb for: '{query}'...")

    search_res = get_tmdb(
        "/search/movie",
        params={"query": query, "page": 1},
        retries=retries,
        timeout=timeout,
    )
    results = search_res.get("results", [])

    if not results:
        search_tv = get_tmdb(
            "/search/tv",
            params={"query": query, "page": 1},
            retries=retries,
            timeout=timeout,
        )
        results = search_tv.get("results", [])
        media_type = "tv"
    else:
        media_type = "movie"

    if not results:
        print(f"No results found on TMDb for: '{query}'")
        return None

    top_item = results[0]
    movie_id = str(top_item["id"])

    # Fast-Path check: Return immediately without disk writes if ID already known in Bronze
    if movie_id in _known_ids:
        existing_mt = _known_media_types.get(movie_id, "")
        if existing_mt and existing_mt != media_type:
            print(
                f"[On-Demand Guard] Skipped cross-media_type conflict for id={movie_id} "
                f"(existing={existing_mt}, incoming={media_type})."
            )
            return None
        print(
            f"[On-Demand] Movie ID {movie_id} ('{top_item.get('title') or top_item.get('name')}') "
            "already exists in Bronze. Returning cached record."
        )
        endpoint = f"/{media_type}/{movie_id}"
        details = get_tmdb(
            endpoint,
            params={"append_to_response": "credits,keywords,reviews"},
            retries=retries,
            timeout=timeout,
        )
        if details:
            rows = build_bronze_rows(details, media_type=media_type)
            return rows["movies_metadata"][0]
        return top_item

    endpoint = f"/{media_type}/{movie_id}"
    details = get_tmdb(
        endpoint,
        params={"append_to_response": "credits,keywords,reviews"},
        retries=retries,
        timeout=timeout,
    )
    if not details:
        print(f"[On-Demand] Failed to fetch details for {media_type} ID: {movie_id}")
        return None

    rows_dict = build_bronze_rows(details, media_type=media_type)
    movie_record = rows_dict["movies_metadata"][0]

    # Thread-safe + cross-process file-locked write across all 6 tables
    with _lock, acquire_pipeline_lock(default_lock_path(RAW_DATA_DIR), owner="fast_path"):
        existing_mt = _known_media_types.get(movie_id, "")
        if existing_mt and existing_mt != media_type:
            print(
                f"[On-Demand Guard] Skipped cross-media_type conflict for id={movie_id} "
                f"(existing={existing_mt}, incoming={media_type})."
            )
            return None
        if movie_id in _known_ids:
            print(f"[On-Demand] Movie ID {movie_id} was already ingested by concurrent thread.")
            return movie_record

        table_files = [
            ("movies_metadata", os.path.join(RAW_DATA_DIR, "movies_metadata.csv"), rows_dict["movies_metadata"]),
            ("credits", os.path.join(RAW_DATA_DIR, "credits.csv"), rows_dict["credits"]),
            ("keywords", os.path.join(RAW_DATA_DIR, "keywords.csv"), rows_dict["keywords"]),
            ("links", os.path.join(RAW_DATA_DIR, "links.csv"), rows_dict["links"]),
            ("ratings", os.path.join(RAW_DATA_DIR, "ratings.csv"), rows_dict["ratings"]),
            ("reviews", os.path.join(RAW_DATA_DIR, "reviews.csv"), rows_dict["reviews"]),
        ]

        written_tables = []
        pending_tables = [t[0] for t in table_files]

        try:
            for tbl_name, file_path, row_list in table_files:
                for row in row_list:
                    append_dict_to_csv(file_path, row, tbl_name)
                written_tables.append(tbl_name)
                pending_tables.remove(tbl_name)

            if merge_bronze_rows_to_delta is not None:
                try:
                    delta_root = os.path.join(RAW_DATA_DIR, "delta")
                    merge_bronze_rows_to_delta(delta_root, rows_dict)
                except Exception as delta_err:
                    print(f"[On-Demand] Warning: Delta MERGE skipped: {sanitize_log_message(str(delta_err))}")

            _known_ids.add(movie_id)
            _known_media_types[movie_id] = media_type
            print(
                f"[On-Demand] Successfully ingested and cached '{movie_record['title']}' "
                "across Bronze CSV + Delta tables."
            )
        except Exception as e:
            print(
                f"[On-Demand] ERROR appending data: {sanitize_log_message(str(e))}. "
                f"Successfully written: {written_tables}. Pending: {pending_tables}"
            )
            raise e

    return movie_record


if __name__ == "__main__":
    import sys

    search_term = sys.argv[1] if len(sys.argv) > 1 else "Everything Everywhere All at Once"
    res = fetch_and_cache_movie_on_demand(search_term)
    if res:
        print("Result Title:", res["title"])
        print("Release Date:", res["release_date"])
        print("Vote Average:", res["vote_average"])

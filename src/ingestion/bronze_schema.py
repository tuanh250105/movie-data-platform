"""
Bronze Layer Schema & Row Transformation Module.
Standardizes schema definitions and row transformations across all Bronze tables:
- movies_metadata (21 columns)
- credits (3 columns)
- keywords (2 columns)
- links (3 columns)
- ratings (4 columns)
- reviews (6 columns)
"""

import json
from typing import Dict, List, Optional

COLUMNS: Dict[str, List[str]] = {
    "movies_metadata": [
        "id", "title", "original_title", "overview", "genres",
        "budget", "revenue", "release_date", "runtime", "popularity",
        "vote_average", "vote_count", "poster_path", "imdb_id",
        "original_language", "status", "tagline", "media_type",
        "production_companies", "production_countries", "spoken_languages"
    ],
    "credits": [
        "id", "cast", "crew"
    ],
    "keywords": [
        "id", "keywords"
    ],
    "links": [
        "movieId", "imdbId", "tmdbId"
    ],
    "ratings": [
        "userId", "movieId", "rating", "timestamp"
    ],
    "reviews": [
        "review_id", "movieId", "movie_title", "review_text", "sentiment", "rating"
    ]
}

def build_bronze_rows(
    details: Dict,
    media_type: str = "movie",
    poster_path: Optional[str] = None
) -> Dict[str, List[Dict]]:
    """
    Transforms raw TMDb API details payload into structured row records matching Bronze schema.
    Returns:
        {
            "movies_metadata": [movie_row],
            "credits": [credits_row],
            "keywords": [keywords_row],
            "links": [links_row],
            "ratings": [ratings_row],
            "reviews": [reviews_rows...]
        }
    """
    movie_id = details.get("id")
    if not movie_id:
        raise ValueError("Missing 'id' in TMDb details dictionary.")

    resolved_poster = poster_path if poster_path is not None else (details.get("poster_path") or "")

    if media_type == "movie":
        runtime = details.get("runtime") or 0
    else:
        episode_runtimes = details.get("episode_run_time") or [45]
        runtime = episode_runtimes[0] if episode_runtimes else 45

    vote_count = details.get("vote_count", 0)

    # 1. movies_metadata record
    movie_row = {
        "id": str(movie_id),
        "title": details.get("title") or details.get("name") or "",
        "original_title": details.get("original_title") or details.get("original_name") or "",
        "overview": details.get("overview", "") or "",
        "genres": json.dumps(details.get("genres", []), ensure_ascii=False),
        "budget": str(details.get("budget", 0)),
        "revenue": str(details.get("revenue", 0)),
        "release_date": details.get("release_date") or details.get("first_air_date") or "",
        "runtime": str(runtime),
        "popularity": str(details.get("popularity", 0.0)),
        "vote_average": str(details.get("vote_average", 0.0)),
        "vote_count": str(vote_count),
        "poster_path": resolved_poster or "",
        "imdb_id": details.get("imdb_id") or f"tt{movie_id}",
        "original_language": details.get("original_language", "en"),
        "status": details.get("status", "Released"),
        "tagline": details.get("tagline", "") or "",
        "media_type": media_type,
        "production_companies": json.dumps(details.get("production_companies", []), ensure_ascii=False),
        "production_countries": json.dumps(details.get("production_countries", []), ensure_ascii=False),
        "spoken_languages": json.dumps(details.get("spoken_languages", []), ensure_ascii=False)
    }

    # 2. credits record (first 10 cast, key crew roles limited to 12)
    credits_obj = details.get("credits", {}) or {}
    cast = credits_obj.get("cast", [])[:10]
    key_crew_jobs = {"Director", "Writer", "Screenplay", "Producer", "Executive Producer"}
    crew = [c for c in credits_obj.get("crew", []) if c.get("job") in key_crew_jobs][:12]
    credits_row = {
        "id": str(movie_id),
        "cast": json.dumps(cast, ensure_ascii=False),
        "crew": json.dumps(crew, ensure_ascii=False)
    }

    # 3. keywords record
    kw_obj = details.get("keywords", {}) or {}
    raw_kw = kw_obj.get("keywords") or kw_obj.get("results") or []
    keywords_row = {
        "id": str(movie_id),
        "keywords": json.dumps(raw_kw, ensure_ascii=False)
    }

    # 4. links record
    links_row = {
        "movieId": str(movie_id),
        "imdbId": (details.get("imdb_id") or "").replace("tt", ""),
        "tmdbId": str(movie_id)
    }

    # 5. ratings seed record
    ratings_row = {
        "userId": "1",
        "movieId": str(movie_id),
        "rating": str(details.get("vote_average", 7.0)),
        "timestamp": "1600000000"
    }

    # 6. reviews records for Sentiment Analysis (content length > 30)
    reviews_rows = []
    reviews_obj = details.get("reviews", {}) or {}
    results = reviews_obj.get("results", []) or []
    for i, rev in enumerate(results[:3]):
        content = (rev.get("content") or "").strip()
        if len(content) > 30:
            raw_rating = (rev.get("author_details") or {}).get("rating")
            rating_val = None
            if raw_rating is not None and str(raw_rating).strip() != "":
                try:
                    rating_val = float(raw_rating)
                except (TypeError, ValueError):
                    rating_val = None
            if rating_val is None:
                rating_str = ""
                sentiment = ""
            else:
                rating_str = str(rating_val)
                sentiment = "positive" if rating_val >= 6.0 else "negative"
            rev_id = rev.get("id") or f"r_{movie_id}_{i}"
            reviews_rows.append({
                "review_id": str(rev_id),
                "movieId": str(movie_id),
                "movie_title": movie_row["title"],
                "review_text": content.replace("\n", " ").replace("\r", ""),
                "sentiment": sentiment,
                "rating": rating_str
            })

    return {
        "movies_metadata": [movie_row],
        "credits": [credits_row],
        "keywords": [keywords_row],
        "links": [links_row],
        "ratings": [ratings_row],
        "reviews": reviews_rows
    }

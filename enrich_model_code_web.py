from __future__ import annotations

import argparse
import hashlib
import html
import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urlparse
from urllib.request import Request, urlopen

import pandas as pd


SPACE_RE = re.compile(r"\s+")
TAG_RE = re.compile(r"<[^>]+>")

POWERTRAIN_TERMS = {
    "plug_in_hybrid": [
        r"\bPHEV\b",
        r"PLUG[- ]?IN HYBRID",
        r"DM[- ]?I\b",
        r"\bDMI\b",
        r"EM[- ]?P\b",
        r"\bEMP\b",
    ],
    "hybrid": [
        r"\bHEV\b",
        r"\bHYBRID\b",
        r"E:HEV",
        r"MILD HYBRID",
        r"FULL HYBRID",
        r"XANG LAI DIEN",
        r"XĂNG LAI ĐIỆN",
    ],
    "ev": [
        r"BATTERY ELECTRIC",
        r"ALL[- ]?ELECTRIC",
        r"FULLY ELECTRIC",
        r"ELECTRIC VEHICLE",
        r"\bBEV\b",
        r"\bEV\b",
        r"XE DIEN",
        r"XE ĐIỆN",
        r"O TO DIEN",
        r"Ô TÔ ĐIỆN",
        r"ELECTRIC MOTOR",
        r"RECHARGE",
    ],
    "diesel": [
        r"\bDIESEL\b",
        r"\bCRDI\b",
        r"\bCRDI\b",
        r"\bTDI\b",
        r"DURATORQ",
        r"DONG CO DAU",
        r"ĐỘNG CƠ DẦU",
        r"MAY DAU",
        r"MÁY DẦU",
    ],
    "gasoline": [
        r"\bGASOLINE\b",
        r"\bPETROL\b",
        r"DONG CO XANG",
        r"ĐỘNG CƠ XĂNG",
        r"MAY XANG",
        r"MÁY XĂNG",
        r"\bTSI\b",
        r"\bT-GDI\b",
        r"\bTGDI\b",
    ],
}

TRUSTED_DOMAIN_HINTS = [
    "vinfastauto.",
    "volvocars.",
    "bmw.",
    "mercedes-benz.",
    "toyota.",
    "honda.",
    "hyundai.",
    "kia.",
    "ford.",
    "byd.",
    "porsche.",
    "lexus.",
    "mitsubishi-motors.",
    "isuzu.",
    "hino.",
]


def normalize_text(value: object) -> str:
    if pd.isna(value):
        return ""
    text = html.unescape(str(value))
    text = text.replace("\xa0", " ").replace("\u200b", " ")
    return SPACE_RE.sub(" ", text.strip())


def normalize_for_match(value: str) -> str:
    return SPACE_RE.sub(" ", value.upper().strip())


def strip_tags(value: str) -> str:
    return SPACE_RE.sub(" ", html.unescape(TAG_RE.sub(" ", value))).strip()


def first_existing_column(columns: list[str], candidates: list[str]) -> str:
    for candidate in candidates:
        if candidate in columns:
            return candidate
    normalized = {normalize_for_match(column): column for column in columns}
    for candidate in candidates:
        wanted = normalize_for_match(candidate)
        for normalized_name, original_name in normalized.items():
            if wanted in normalized_name:
                return original_name
    raise KeyError(f"None of these columns exist: {candidates}")


def top_value(values: pd.Series) -> str:
    cleaned = values.fillna("").map(normalize_text)
    non_blank = cleaned[cleaned.ne("")]
    if non_blank.empty:
        return ""
    return str(non_blank.value_counts().index[0])


def search_url(query: str) -> str:
    return "https://duckduckgo.com/html/?" + urlencode({"q": query})


def search_urls(query: str) -> list[str]:
    encoded = urlencode({"q": query})
    return [
        "https://duckduckgo.com/html/?" + encoded,
        "https://html.duckduckgo.com/html/?" + encoded,
        "https://lite.duckduckgo.com/lite/?" + encoded,
    ]


def request_text(url: str, timeout: int = 8, limit_bytes: int = 300_000) -> str:
    request = Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0",
        },
    )
    with urlopen(request, timeout=timeout) as response:
        return response.read(limit_bytes).decode("utf-8", "ignore")


def decode_duckduckgo_href(href: str) -> str:
    href = html.unescape(href)
    parsed = urlparse(href)
    query = parse_qs(parsed.query)
    if "uddg" in query and query["uddg"]:
        return query["uddg"][0]
    return href


def parse_search_results(page_html: str, limit: int) -> list[dict[str, str]]:
    anchors = list(re.finditer(r'<a[^>]+class="result__a"[^>]+href="([^"]+)"[^>]*>(.*?)</a>', page_html, re.S))
    if not anchors:
        anchors = list(re.finditer(r'<a[^>]+class="result-link"[^>]+href="([^"]+)"[^>]*>(.*?)</a>', page_html, re.S))
    results: list[dict[str, str]] = []
    for index, anchor in enumerate(anchors[:limit]):
        end = anchors[index + 1].start() if index + 1 < len(anchors) else len(page_html)
        block = page_html[anchor.end() : end]
        snippet_match = re.search(r'class="result__snippet"[^>]*>(.*?)</a>', block, re.S)
        url = decode_duckduckgo_href(anchor.group(1))
        results.append(
            {
                "title": strip_tags(anchor.group(2)),
                "url": url,
                "snippet": strip_tags(snippet_match.group(1)) if snippet_match else "",
            }
        )
    return results


def cache_key(query: str) -> str:
    return hashlib.sha256(query.encode("utf-8")).hexdigest()[:24]


def load_cache(path: Path) -> dict[str, dict[str, object]]:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def save_cache(path: Path, cache: dict[str, dict[str, object]]) -> None:
    path.write_text(json.dumps(cache, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")


def fetch_search_results(query: str, cache: dict[str, dict[str, object]], result_limit: int, delay: float) -> dict[str, object]:
    key = cache_key(query)
    if key in cache:
        return cache[key]

    record: dict[str, object] = {
        "query": query,
        "searched_at": datetime.now(timezone.utc).isoformat(),
        "results": [],
        "error": "",
    }
    try:
        errors: list[str] = []
        for url in search_urls(query):
            try:
                page = request_text(url)
                results = parse_search_results(page, result_limit)
            except (HTTPError, URLError, TimeoutError, OSError) as error:
                errors.append(f"{type(error).__name__}: {error}")
                continue
            if results:
                record["results"] = results
                break
        if not record["results"] and errors:
            record["error"] = " | ".join(errors)
    except (HTTPError, URLError, TimeoutError, OSError) as error:
        record["error"] = f"{type(error).__name__}: {error}"

    cache[key] = record
    if delay > 0:
        time.sleep(delay)
    return record


def fetch_page_excerpt(url: str) -> str:
    try:
        page = request_text(url, timeout=20, limit_bytes=180_000)
    except (HTTPError, URLError, TimeoutError, OSError, ValueError):
        return ""
    text = strip_tags(page)
    return text[:12_000]


def enrich_result_pages(record: dict[str, object], page_limit: int, delay: float) -> None:
    if page_limit <= 0:
        return
    results = record.get("results", [])
    if not isinstance(results, list):
        return
    fetched = 0
    for result in results:
        if fetched >= page_limit:
            return
        if not isinstance(result, dict):
            continue
        if result.get("page_excerpt"):
            fetched += 1
            continue
        url = str(result.get("url", ""))
        if not url.startswith(("http://", "https://")):
            continue
        result["page_excerpt"] = fetch_page_excerpt(url)
        fetched += 1
        if delay > 0:
            time.sleep(delay)


def term_score(text: str) -> dict[str, int]:
    normalized = normalize_for_match(text)
    scores: dict[str, int] = {}
    for powertrain_class, patterns in POWERTRAIN_TERMS.items():
        score = 0
        for pattern in patterns:
            score += len(re.findall(pattern, normalized, re.I))
        if score:
            scores[powertrain_class] = score
    return scores


def trusted_domain_score(url: str) -> int:
    domain = urlparse(url).netloc.lower()
    return 1 if any(hint in domain for hint in TRUSTED_DOMAIN_HINTS) else 0


def classify_results(results: list[dict[str, str]]) -> dict[str, object]:
    weighted_scores = {powertrain_class: 0 for powertrain_class in POWERTRAIN_TERMS}
    evidence_parts: list[str] = []
    trusted_hits = 0

    for result in results:
        title = result.get("title", "")
        snippet = result.get("snippet", "")
        page_excerpt = result.get("page_excerpt", "")
        url = result.get("url", "")
        trusted_hits += trusted_domain_score(url)
        title_scores = term_score(title)
        snippet_scores = term_score(snippet)
        page_scores = term_score(page_excerpt)
        for powertrain_class, score in title_scores.items():
            weighted_scores[powertrain_class] += score * 3
        for powertrain_class, score in snippet_scores.items():
            weighted_scores[powertrain_class] += score * 2
        for powertrain_class, score in page_scores.items():
            weighted_scores[powertrain_class] += score
        if title_scores or snippet_scores or page_scores:
            evidence_parts.append(f"{title} | {snippet} | {url}")

    ranked = sorted(weighted_scores.items(), key=lambda item: item[1], reverse=True)
    top_class, top_score = ranked[0]
    second_score = ranked[1][1] if len(ranked) > 1 else 0
    if top_score == 0:
        return {
            "web_powertrain_class": "",
            "web_confidence": "no_signal",
            "web_score": 0,
            "web_score_detail": json.dumps(weighted_scores, ensure_ascii=False),
            "web_evidence": "",
        }

    margin = top_score - second_score
    if top_score >= 8 and margin >= 4 and trusted_hits:
        confidence = "high"
    elif top_score >= 5 and margin >= 3:
        confidence = "medium"
    else:
        confidence = "low"

    return {
        "web_powertrain_class": top_class,
        "web_confidence": confidence,
        "web_score": top_score,
        "web_score_detail": json.dumps(weighted_scores, ensure_ascii=False),
        "web_evidence": " || ".join(evidence_parts[:3]),
    }


def build_queries(row: pd.Series) -> list[str]:
    model = row["model_for_search"]
    brand = row["brand"]
    queries: list[str] = []
    if model:
        if brand:
            queries.append(f"{brand} {model} engine specs")
            queries.append(f"{brand} {model} diesel engine")
            queries.append(f'"{model}" {brand} engine specs fuel powertrain')
            queries.append(f'"{model}" {brand} diesel gasoline electric hybrid')
        queries.append(f"{model} engine specs")
        queries.append(f'"{model}" specifications engine fuel')
        queries.append(f'"{model}" powertrain')
    return list(dict.fromkeys(queries))


def recommendation_action(original_class: str, original_confidence: str, web_class: str, web_confidence: str) -> tuple[str, str]:
    if not web_class or web_confidence == "no_signal":
        return original_class, "no_web_signal"
    if web_confidence == "low":
        return original_class, "web_signal_low_only"
    if original_class == web_class:
        return original_class, "web_confirms_existing"
    if original_confidence == "low":
        return web_class, "web_upgrades_low_confidence"
    if original_confidence == "medium" and web_confidence == "high":
        return web_class, "web_high_confidence_replaces_medium"
    return original_class, "web_conflicts_needs_review"


def write_workbook(output_path: Path, sheets: dict[str, pd.DataFrame]) -> None:
    with pd.ExcelWriter(output_path, engine="openpyxl") as writer:
        for sheet_name, df in sheets.items():
            df.to_excel(writer, sheet_name=sheet_name[:31], index=False)
        for worksheet in writer.book.worksheets:
            worksheet.freeze_panes = "A2"
            worksheet.auto_filter.ref = worksheet.dimensions
            for column_cells in worksheet.columns:
                header = str(column_cells[0].value or "")
                worksheet.column_dimensions[column_cells[0].column_letter].width = min(max(len(header) + 2, 12), 60)


def generate(args: argparse.Namespace) -> Path:
    df = pd.read_excel(args.organized_workbook, sheet_name="organized_rows", dtype=str).fillna("")
    columns = list(df.columns)
    source_model_col = first_existing_column(columns, ["(10)\xa0Model", "Model"])
    brand_col = first_existing_column(columns, ["(9)\xa0Brand", "Brand"])
    vehicle_type_col = first_existing_column(columns, ["(8)\xa0Type of\xa0vehicle", "Type of vehicle"])

    confidence_values = {value.strip() for value in args.confidence.split(",") if value.strip()}
    target_rows = df[df["__powertrain_confidence"].isin(confidence_values)].copy()

    signatures = (
        target_rows.groupby(["__model_canonical", brand_col, vehicle_type_col, "__powertrain_class", "__powertrain_confidence"], dropna=False)
        .agg(
            rows=("__powertrain_class", "size"),
            source_model=(source_model_col, top_value),
            powertrain_evidence=("__powertrain_evidence", top_value),
        )
        .reset_index()
        .rename(columns={brand_col: "brand", vehicle_type_col: "vehicle_type"})
        .sort_values("rows", ascending=False)
    )
    signatures["model_for_search"] = signatures["__model_canonical"].where(signatures["__model_canonical"].ne(""), signatures["source_model"])
    signatures = signatures[signatures["model_for_search"].ne("")].copy()
    if args.max_signatures > 0:
        signatures = signatures.head(args.max_signatures).copy()

    cache_path = args.cache
    cache = load_cache(cache_path)
    evidence_rows: list[dict[str, object]] = []
    for _, signature in signatures.iterrows():
        queries = build_queries(signature)
        all_results: list[dict[str, str]] = []
        errors: list[str] = []
        for query in queries[: args.query_variants]:
            record = fetch_search_results(query, cache, args.result_limit, args.delay)
            enrich_result_pages(record, args.fetch_pages, args.delay)
            save_cache(cache_path, cache)
            results = record.get("results", [])
            if isinstance(results, list):
                all_results.extend(result for result in results if isinstance(result, dict))
            if record.get("error"):
                errors.append(str(record.get("error")))
        classification = classify_results(all_results)
        recommended_class, action = recommendation_action(
            str(signature["__powertrain_class"]),
            str(signature["__powertrain_confidence"]),
            str(classification["web_powertrain_class"]),
            str(classification["web_confidence"]),
        )
        evidence_rows.append(
            {
                **signature.to_dict(),
                "query": " || ".join(queries[: args.query_variants]),
                "search_error": " | ".join(errors),
                "result_count": len(all_results),
                **classification,
                "recommended_powertrain_class": recommended_class,
                "web_action": action,
            }
        )
        save_cache(cache_path, cache)

    evidence = pd.DataFrame(evidence_rows)
    if evidence.empty:
        evidence = pd.DataFrame(columns=["__model_canonical", "brand", "vehicle_type", "web_powertrain_class", "web_confidence"])

    merge_cols = ["__model_canonical", "brand", "vehicle_type", "__powertrain_class", "__powertrain_confidence"]
    enriched_rows = target_rows.rename(columns={brand_col: "brand", vehicle_type_col: "vehicle_type"}).merge(
        evidence[
            merge_cols
            + [
                "web_powertrain_class",
                "web_confidence",
                "web_score",
                "web_evidence",
                "recommended_powertrain_class",
                "web_action",
            ]
        ],
        on=merge_cols,
        how="left",
    )

    summary = pd.DataFrame(
        [
            {"metric": "target_rows", "value": len(target_rows)},
            {"metric": "searched_signatures", "value": len(evidence)},
            {"metric": "cache_file", "value": str(cache_path)},
            {"metric": "confidence_filter", "value": args.confidence},
            {"metric": "max_signatures", "value": args.max_signatures},
        ]
    )
    action_summary = evidence["web_action"].value_counts(dropna=False).rename_axis("web_action").reset_index(name="signatures")
    web_class_summary = evidence["web_powertrain_class"].fillna("").replace("", "<no_signal>").value_counts().rename_axis("web_powertrain_class").reset_index(name="signatures")

    output_path = args.output or args.organized_workbook.with_name(args.organized_workbook.stem + "_model_web_enrichment.xlsx")
    write_workbook(
        output_path,
        {
            "summary": summary,
            "web_action_summary": action_summary,
            "web_class_summary": web_class_summary,
            "web_signature_evidence": evidence,
            "web_enriched_rows": enriched_rows,
        },
    )
    return output_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Search model codes from column J and produce source-backed powertrain evidence.")
    parser.add_argument("organized_workbook", type=Path, help="Workbook generated by organize_vehicle_dataset.py")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--cache", type=Path, default=Path("model_code_web_cache.json"))
    parser.add_argument("--confidence", default="low", help="Comma-separated original confidence values to research, e.g. low or medium,low")
    parser.add_argument("--max-signatures", type=int, default=50, help="0 means all matching signatures")
    parser.add_argument("--result-limit", type=int, default=8)
    parser.add_argument("--query-variants", type=int, default=3)
    parser.add_argument("--fetch-pages", type=int, default=0, help="Fetch this many result pages per query and score their text")
    parser.add_argument("--delay", type=float, default=1.0)
    args = parser.parse_args()

    output_path = generate(args)
    print(output_path)


if __name__ == "__main__":
    main()
from __future__ import annotations

import argparse
import csv
import re
import time
from dataclasses import asdict, dataclass
from typing import Iterable
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup
from ddgs import DDGS


HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"
    )
}

EMAIL_RE = re.compile(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", re.I)
TITLE_RE = re.compile(
    r"\b(owner|founder|co[- ]?founder|practice manager|office manager|manager|director|principal|chief executive|ceo|president)\b",
    re.I,
)
NAME_TITLE_RE = re.compile(
    r"(?P<name>[A-Z][a-z]+(?:\s+[A-Z][a-z.'-]+){1,3})\s*[-,|]\s*(?P<title>Owner|Founder|Co-Founder|Practice Manager|Office Manager|Manager|Director|CEO|President)",
    re.I,
)


@dataclass
class Lead:
    clinic_name: str = ""
    website: str = ""
    contact_email: str = ""
    contact_page: str = ""
    contact_name: str = ""
    contact_title: str = ""
    linkedin_url: str = ""
    source_url: str = ""
    confidence: str = "low"


def search_web(query: str, max_results: int = 10) -> list[dict]:
    with DDGS(verify=False) as ddgs:
        return list(ddgs.text(query, max_results=max_results))


def clean_url(url: str) -> str:
    parsed = urlparse(url)
    return parsed._replace(query="", fragment="").geturl()


def fetch(url: str, timeout: int = 12) -> str:
    response = requests.get(url, headers=HEADERS, timeout=timeout)
    response.raise_for_status()
    content_type = response.headers.get("content-type", "")
    if "text" not in content_type and "html" not in content_type:
        return ""
    return response.text[:750_000]


def soup_text(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    return soup.get_text(" ", strip=True)


def find_contact_page(base_url: str, html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    candidates = []
    for link in soup.find_all("a", href=True):
        label = " ".join([link.get_text(" ", strip=True), link["href"]]).lower()
        if any(word in label for word in ("contact", "appointment", "about", "team", "staff")):
            candidates.append(urljoin(base_url, link["href"]))
    for preferred in ("contact", "about", "team", "staff"):
        for url in candidates:
            if preferred in url.lower():
                return clean_url(url)
    return clean_url(candidates[0]) if candidates else ""


def extract_email(*texts: str) -> str:
    for text in texts:
        match = EMAIL_RE.search(text or "")
        if match:
            email = match.group(0).strip(".;,)")
            if not email.lower().endswith((".png", ".jpg", ".jpeg", ".webp")):
                return email
    return ""


def extract_person(text: str) -> tuple[str, str]:
    match = NAME_TITLE_RE.search(text)
    if match:
        return match.group("name").strip(), match.group("title").strip()

    sentences = re.split(r"(?<=[.!?])\s+", text)
    for sentence in sentences:
        if TITLE_RE.search(sentence):
            names = re.findall(r"\b[A-Z][a-z]+(?:\s+[A-Z][a-z.'-]+){1,3}\b", sentence)
            if names:
                title = TITLE_RE.search(sentence).group(0)
                return names[0].strip(), title.title()
    return "", ""


def extract_clinic_name(result: dict, html: str = "") -> str:
    title = result.get("title") or ""
    if title:
        return re.split(r"\s[-|]\s", title)[0].strip()
    if html:
        soup = BeautifulSoup(html, "html.parser")
        if soup.title and soup.title.string:
            return re.split(r"\s[-|]\s", soup.title.string)[0].strip()
    return ""


def linkedin_for(clinic_name: str, person_name: str = "") -> str:
    q = f'site:linkedin.com/in "{person_name}" "{clinic_name}"' if person_name else f'site:linkedin.com/in "{clinic_name}" owner founder'
    for result in search_web(q, max_results=5):
        url = result.get("href") or result.get("url") or ""
        if "linkedin.com/in/" in url:
            return clean_url(url)
    return ""


def enrich_result(result: dict, delay: float = 0.5) -> Lead:
    url = clean_url(result.get("href") or result.get("url") or "")
    body = result.get("body") or ""
    lead = Lead(website=url, source_url=url)
    html = ""

    try:
        html = fetch(url)
    except Exception:
        html = ""

    text = soup_text(html) if html else body
    lead.clinic_name = extract_clinic_name(result, html)
    lead.contact_email = extract_email(html, text, body)
    lead.contact_page = find_contact_page(url, html) if html else ""
    lead.contact_name, lead.contact_title = extract_person(text)

    if lead.contact_page and not lead.contact_email:
        time.sleep(delay)
        try:
            contact_html = fetch(lead.contact_page)
            contact_text = soup_text(contact_html)
            lead.contact_email = extract_email(contact_html, contact_text)
            if not lead.contact_name:
                lead.contact_name, lead.contact_title = extract_person(contact_text)
        except Exception:
            pass

    if lead.clinic_name:
        lead.linkedin_url = linkedin_for(lead.clinic_name, lead.contact_name)

    score = sum(bool(v) for v in [lead.contact_email, lead.contact_page, lead.contact_name, lead.linkedin_url])
    lead.confidence = "high" if score >= 3 else "medium" if score >= 2 else "low"
    return lead


def build_query(query: str | None, companies: Iterable[str]) -> str:
    if query:
        return f'"{query}" clinic practice "contact" owner founder "practice manager" email -wikipedia -dermnet'
    company_bits = " OR ".join(f'"{company.strip()}"' for company in companies if company.strip())
    return f"({company_bits}) owner founder practice manager contact email"


def find_leads(query: str | None, companies: Iterable[str], limit: int) -> list[Lead]:
    search_query = build_query(query, companies)
    results = search_web(search_query, max_results=max(limit * 3, 15))
    leads: list[Lead] = []
    seen_domains: set[str] = set()

    for result in results:
        url = result.get("href") or result.get("url") or ""
        domain = urlparse(url).netloc.lower().removeprefix("www.")
        if not domain or domain in seen_domains:
            continue
        if any(
            blocked in domain
            for blocked in (
                "facebook.com",
                "instagram.com",
                "yelp.com",
                "healthgrades.com",
                "zocdoc.com",
                "wikipedia.org",
                "wikidata.org",
                "webmd.com",
                "mayoclinic.org",
                "aad.org",
                "nih.gov",
                "dermnetnz.org",
            )
        ):
            continue
        seen_domains.add(domain)
        leads.append(enrich_result(result))
        if len(leads) >= limit:
            break
        time.sleep(0.6)

    return leads


def write_csv(leads: list[Lead], path: str) -> None:
    fields = list(asdict(Lead()).keys())
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for lead in leads:
            writer.writerow(asdict(lead))


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Find public clinic owner/founder/manager leads.")
    parser.add_argument("--query", help='Search query, e.g. "dermatology clinic USA"')
    parser.add_argument("--companies", nargs="*", default=[], help="Specific clinic/company names to search")
    parser.add_argument("--limit", type=int, default=10, help="Maximum leads to return")
    parser.add_argument("--output", default="results.csv", help="CSV output path")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if not args.query and not args.companies:
        raise SystemExit("Use --query or --companies.")
    leads = find_leads(args.query, args.companies, args.limit)
    write_csv(leads, args.output)
    print(f"Wrote {len(leads)} leads to {args.output}")


if __name__ == "__main__":
    main()

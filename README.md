# Clinic Lead Finder

Small public-web lead finder for Socialsect prospecting.

It takes either a search query like `dermatology clinic USA` or a list of clinic/company names, searches the public web, visits public pages, and exports a CSV with:

- clinic name
- website
- public contact email, when visible
- contact page URL
- likely owner, founder, or practice manager name/title when visible
- public LinkedIn profile URL when discoverable through search
- source URL and confidence

No login-walled scraping is used. It does not use Apollo, LinkedIn sessions, browser cookies, or private data.

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Run

Search by query:

```bash
python cli.py --query "dermatology clinic USA" --limit 10 --output results.csv
```

Search by known clinic names:

```bash
python cli.py --companies "Skin Wellness Dermatology" "ABC Dental Clinic" --output results.csv
```

## CSV columns

`clinic_name, website, contact_email, contact_page, contact_name, contact_title, linkedin_url, source_url, confidence`

## Notes

- Treat this as a first-pass prospecting helper, not a verified contact database.
- Public websites vary a lot. Some clinics hide emails behind forms, some list only a contact page, and some do not publish owner details.
- LinkedIn URLs are found only through public search snippets and public result pages.
- For better accuracy later, add a manual review step before importing into a sequence.

## Demo

See `samples/dermatology_clinic_usa_demo.csv` for a sample 10-row output for `dermatology clinic USA`.

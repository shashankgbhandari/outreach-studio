import re
from urllib.parse import urlparse

def clean_text(text):
    # Remove HTML tags
    text = re.sub(r'<[^>]*?>', '', text)
    # Remove URLs
    text = re.sub(r'http[s]?://(?:[a-zA-Z]|[0-9]|[$-_@.&+]|[!*\\(\\),]|(?:%[0-9a-fA-F][0-9a-fA-F]))+', '', text)
    # Remove special characters
    text = re.sub(r'[^a-zA-Z0-9 ]', '', text)
    # Replace multiple spaces with a single space
    text = re.sub(r'\s{2,}', ' ', text)
    # Trim leading and trailing whitespace
    return text.strip()


def extract_contact_signals(raw_html_or_text: str, source_url: str = "") -> dict:
    email_pattern = re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}")
    ignored_local_prefixes = (
        "noreply", "no-reply", "donotreply", "privacy", "legal", "abuse",
        "postmaster", "webmaster",
    )
    ignored_image_suffixes = (".png", ".jpg", ".svg", ".webp")
    generic_domains = {"gmail.com", "yahoo.com", "outlook.com", "hotmail.com"}

    extracted_emails = []
    seen = set()
    for match in email_pattern.findall(raw_html_or_text or ""):
        normalized = match.lower()
        local_part, _, domain = normalized.partition("@")
        if local_part.startswith(ignored_local_prefixes) or local_part.endswith(ignored_image_suffixes):
            continue
        if normalized not in seen:
            seen.add(normalized)
            extracted_emails.append(match)

    inferred_domain = ""
    for email in extracted_emails:
        email_domain = email.rsplit("@", 1)[-1].lower()
        if email_domain not in generic_domains:
            inferred_domain = email_domain
            break

    if not inferred_domain and source_url:
        parsed = urlparse(source_url if "://" in source_url else f"//{source_url}")
        host = parsed.netloc.split("@")[-1].split(":")[0].lower()
        prefixes = ("www.", "careers.", "jobs.", "boards.", "apply.")
        changed = True
        while changed:
            changed = False
            for prefix in prefixes:
                if host.startswith(prefix):
                    host = host[len(prefix):]
                    changed = True
        ats_domains = (
            "greenhouse.io", "lever.co", "ashbyhq.com", "workday.com",
            "myworkdayjobs.com", "smartrecruiters.com", "linkedin.com",
            "indeed.com", "naukri.com",
        )
        if host and not any(host == ats or host.endswith(f".{ats}") for ats in ats_domains):
            inferred_domain = host

    return {"extracted_emails": extracted_emails, "inferred_domain": inferred_domain}

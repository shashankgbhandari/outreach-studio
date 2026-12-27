import os
import re
import socket
import smtplib
import subprocess
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.mime.application import MIMEApplication
from dotenv import load_dotenv

load_dotenv()


def validate_email_deliverability(recipient_email: str) -> tuple[bool, str]:
    email = (recipient_email or "").strip()
    if not re.fullmatch(r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$", email):
        return False, "Invalid email format."

    domain = email.rsplit("@", 1)[-1].lower()
    blocked_domains = {"test.com", "example.com", "fake.com", "mailinator.com", "tempmail.com", "yopmail.com"}
    if any(domain == blocked or domain.endswith(f".{blocked}") for blocked in blocked_domains):
        return False, "Disposable or placeholder email domains are not accepted."

    try:
        socket.getaddrinfo(domain, None)
    except OSError:
        return False, "The email domain could not be found in DNS."

    if domain in {"gmail.com", "googlemail.com"}:
        return True, ""

    try:
        lookup = subprocess.run(
            ["nslookup", "-type=mx", domain],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False, "The email domain could not be verified. Please enter a valid Gmail or Google Workspace email address."

    output = f"{lookup.stdout}\n{lookup.stderr}"
    output_lower = output.lower()
    missing_markers = ("non-existent domain", "nxdomain", "can't find", "not found", "no mail exchanger")
    has_mx_record = "mail exchanger" in output_lower or "mx preference" in output_lower
    if lookup.returncode != 0 or not has_mx_record or any(marker in output_lower for marker in missing_markers):
        return False, "The email domain could not be found in DNS."

    google_mx = "google" in output_lower or "googlemail" in output_lower
    if not google_mx:
        return False, "Please enter a valid Gmail or Google Workspace email address."

    if domain in {"gmail.com", "googlemail.com"}:
        smtp = None
        try:
            smtp = smtplib.SMTP("gmail-smtp-in.l.google.com", 25, timeout=5)
            smtp.ehlo("verify.local")
            smtp.mail("verify@gmail.com")
            code, msg = smtp.rcpt(email)
            response = str(msg).lower()
            if code in (550, 551, 553) or "does not exist" in response or "no such user" in response:
                return False, "This Gmail address does not exist. Please check the spelling and enter a valid Google email."
        except Exception:
            # Many networks block outbound SMTP on port 25. MX and domain validation
            # remain useful in that case, so continue with the validated Google domain.
            pass
        finally:
            if smtp is not None:
                try:
                    smtp.quit()
                except Exception:
                    pass

    return True, ""

def parse_subject_and_body(raw_email: str, default_subject: str = "Application / Partnership Inquiry"):
    lines = raw_email.strip().splitlines()
    subject = default_subject
    body_lines = []
    for idx, line in enumerate(lines):
        if idx == 0 and line.lower().startswith("subject:"):
            subject = line.split(":", 1)[1].strip()
        else:
            body_lines.append(line)
    body = "\n".join(body_lines).lstrip()
    return subject, body


def send_verification_otp(
    recipient_email: str,
    otp_code: str,
    workspace_label: str = "Outreach Studio",
):
    is_deliverable, reason = validate_email_deliverability(recipient_email)
    failure_message = "Email address not found or cannot receive mail. Please check for typos and enter a valid Google email."
    if not is_deliverable:
        raise ValueError(reason)

    sender = os.getenv("SENDER_EMAIL")
    password = os.getenv("SENDER_APP_PASSWORD")

    if not sender or not password:
        raise ValueError("Missing SENDER_EMAIL or SENDER_APP_PASSWORD in .env")
    message = MIMEMultipart()
    message["From"] = sender
    message["To"] = recipient_email
    message["Subject"] = "Outreach Studio — Verification Code"
    message.attach(MIMEText(
        f"Your verification code for {workspace_label} is {otp_code}.\n\n"
        "Enter this 6-digit code in Outreach Studio to continue. The code expires in 5 minutes.",
        "plain",
        "utf-8",
    ))

    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465) as server:
            server.login(sender, password)
            server.send_message(message)
    except (smtplib.SMTPRecipientsRefused, smtplib.SMTPDataError, socket.gaierror) as exc:
        raise ValueError(failure_message) from exc
    except Exception as exc:
        raise ValueError(failure_message) from exc

def send_outreach_email(
    recipient_email: str,
    raw_email_text: str,
    custom_subject: str = "",
    attachment_bytes: bytes = None,
    attachment_name: str = None,
    sender_email: str = None,
    app_password: str = None
):
    sender = sender_email or os.getenv("SENDER_EMAIL")
    password = app_password or os.getenv("SENDER_APP_PASSWORD")

    if not sender or not password:
        raise ValueError("Missing SENDER_EMAIL or SENDER_APP_PASSWORD in .env")
    if not recipient_email or "@" not in recipient_email:
        raise ValueError("Please enter a valid recipient email address.")

    parsed_subject, body = parse_subject_and_body(raw_email_text)
    final_subject = custom_subject.strip() if custom_subject.strip() else parsed_subject

    msg = MIMEMultipart()
    msg["From"] = sender
    msg["To"] = recipient_email
    msg["Subject"] = final_subject
    msg.attach(MIMEText(body, "plain", "utf-8"))

    if attachment_bytes and attachment_name:
        part = MIMEApplication(attachment_bytes, Name=attachment_name)
        part["Content-Disposition"] = f'attachment; filename="{attachment_name}"'
        msg.attach(part)

    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as server:
        server.login(sender, password)
        server.send_message(msg)

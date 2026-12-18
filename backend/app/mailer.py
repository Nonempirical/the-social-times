"""Mailing lists: a magazine's issues emailed, as a PDF, to people who confirmed they want them.

Each address is invited first and only receives issues after clicking "Yes" (double opt-in).
Every email carries an unsubscribe link and the List-Unsubscribe headers mail programs show as a button.
MAIL_MODE picks how mail leaves: log (.eml files in DATA_DIR/outbox), smtp, or resend (HTTPS API).
"""
import base64
import html
import logging
import re
import secrets
import smtplib
import ssl
import threading
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import make_msgid, parseaddr

import requests

from . import config, links
from .db import ex, now_iso, parse_dt, q, q1

log = logging.getLogger("mailer")
_send_lock = threading.Lock()  # a manual and an automatic send of the same issue don't overlap
EMAIL = re.compile(r"^[^@\s<>\"',;]+@[^@\s<>\"',;]+\.[A-Za-z]{2,}$")
INVITE_EVERY = timedelta(hours=24)

# English text is the key; each entry is [Swedish, German] (as in the frontend's i18n.js)
TEXTS = {
    "{who} would like to send you their printed magazine “{title}”.": [
        "{who} vill skicka sin tryckta tidning ”{title}” till dig.",
        "{who} möchte dir das gedruckte Magazin „{title}“ schicken."],
    "Someone": ["Någon", "Jemand"],
    "It is made from the Instagram posts of people they care about, and arrives as a PDF you can read or print.": [
        "Den görs av Instagraminlägg från människor de bryr sig om och kommer som en PDF som du kan läsa eller skriva ut.",
        "Es entsteht aus Instagram-Beiträgen von Menschen, die ihnen wichtig sind, und kommt als PDF zum Lesen oder Drucken."],
    "Do you want to receive it?": ["Vill du få den?", "Möchtest du es bekommen?"],
    "Yes, send it to me": ["Ja, skicka den till mig", "Ja, schick es mir"],
    "If you don't want it, ignore this email: you won't hear from us again.": [
        "Om du inte vill ha den kan du strunta i det här mejlet: du hör inte av oss igen.",
        "Wenn du es nicht möchtest, ignoriere diese E-Mail: Du hörst dann nicht wieder von uns."],
    "Would you like to receive “{title}”?": ["Vill du få ”{title}”?", "Möchtest du „{title}“ bekommen?"],
    "{title} No. {n}": ["{title} nr {n}", "{title} Nr. {n}"],
    "Here is the new issue of “{title}”, sent to you by {who}.": [
        "Här är det nya numret av ”{title}”, skickat till dig av {who}.",
        "Hier ist die neue Ausgabe von „{title}“, geschickt von {who}."],
    "The magazine is attached as a PDF.": ["Tidningen finns som bifogad PDF.", "Das Magazin ist als PDF angehängt."],
    "Download the magazine (PDF)": ["Ladda ner tidningen (PDF)", "Magazin herunterladen (PDF)"],
    "The link works for 30 days.": ["Länken fungerar i 30 dagar.", "Der Link funktioniert 30 Tage lang."],
    "Unsubscribe": ["Avsluta prenumerationen", "Abbestellen"],
    "You receive this because you confirmed that you want this magazine.": [
        "Du får det här eftersom du har bekräftat att du vill ha tidningen.",
        "Du bekommst das, weil du bestätigt hast, dass du dieses Magazin möchtest."],
    "Confirm": ["Bekräfta", "Bestätigen"],
    "Receive “{title}” by email?": ["Få ”{title}” via mejl?", "„{title}“ per E-Mail bekommen?"],
    "Stop receiving “{title}”?": ["Sluta få ”{title}”?", "„{title}“ nicht mehr bekommen?"],
    "Yes, stop sending it": ["Ja, sluta skicka den", "Ja, nicht mehr schicken"],
    "Done. You will receive the next issues of “{title}”.": [
        "Klart. Du får nästa nummer av ”{title}”.", "Erledigt. Du bekommst die nächsten Ausgaben von „{title}“."],
    "Done. You won't receive “{title}” any more.": [
        "Klart. Du får inte ”{title}” längre.", "Erledigt. Du bekommst „{title}“ nicht mehr."],
    "This link is no longer valid.": ["Länken gäller inte längre.", "Dieser Link ist nicht mehr gültig."],
}
LANGS = ("en", "sv", "de")


def enabled() -> bool:
    return config.MAIL_MODE in ("log", "smtp", "resend")


def tr(lang: str, text: str, **kw) -> str:
    i = LANGS.index(lang) if lang in LANGS else 0
    out = TEXTS[text][i - 1] if i and text in TEXTS else text
    for k, v in kw.items():
        out = out.replace("{" + k + "}", str(v))
    return out


def valid_email(email: str) -> bool:
    return bool(EMAIL.match(email)) and len(email) <= 254


def base_url() -> str:
    return config.PUBLIC_URL or "http://localhost:8000"


def new_token() -> str:
    return secrets.token_urlsafe(24)


def _owner(recipient: dict) -> tuple[dict, dict, str]:
    """The recipient's magazine, its participant, and the language to write in."""
    mag = q1("SELECT * FROM magazines WHERE id=?", (recipient["magazine_id"],))
    user = q1("SELECT * FROM users WHERE id=?", (mag["user_id"],))
    return mag, user, (user.get("lang") or "en")


def _link(kind: str, token: str) -> str:
    return f"{base_url()}/api/mail/{kind}/{token}"


# ------------------------------------------------------------------ delivery ----
def deliver(to: str, subject: str, text: str, body_html: str, attachment: tuple[str, bytes] | None = None,
            unsubscribe_url: str | None = None) -> None:
    """Send one email. Raises on failure (the caller records it)."""
    msg = EmailMessage()
    msg["From"] = config.MAIL_FROM
    msg["To"] = to
    msg["Subject"] = subject
    msg["Message-ID"] = make_msgid(domain=(parseaddr(config.MAIL_FROM)[1].split("@")[-1] or "localhost"))
    headers = {}
    if unsubscribe_url:
        headers = {"List-Unsubscribe": f"<{unsubscribe_url}>", "List-Unsubscribe-Post": "List-Unsubscribe=One-Click"}
        for k, v in headers.items():
            msg[k] = v
    msg.set_content(text)
    msg.add_alternative(body_html, subtype="html")
    if attachment:
        msg.add_attachment(attachment[1], maintype="application", subtype="pdf", filename=attachment[0])

    if config.MAIL_MODE == "log":
        config.OUTBOX_DIR.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")
        safe = re.sub(r"[^A-Za-z0-9.@_-]+", "_", to)
        (config.OUTBOX_DIR / f"{stamp}_{safe}.eml").write_bytes(bytes(msg))
        log.info("mail to %s written to the outbox: %s", to, subject)
    elif config.MAIL_MODE == "smtp":
        if config.SMTP_SSL:
            server = smtplib.SMTP_SSL(config.SMTP_HOST, config.SMTP_PORT, timeout=30, context=ssl.create_default_context())
        else:
            server = smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT, timeout=30)
        with server as s:
            if not config.SMTP_SSL:
                s.starttls(context=ssl.create_default_context())
            if config.SMTP_USER:
                s.login(config.SMTP_USER, config.SMTP_PASSWORD)
            s.send_message(msg)
    elif config.MAIL_MODE == "resend":
        body = {"from": config.MAIL_FROM, "to": [to], "subject": subject, "text": text, "html": body_html}
        if headers:
            body["headers"] = headers
        if attachment:
            body["attachments"] = [{"filename": attachment[0], "content": base64.b64encode(attachment[1]).decode()}]
        r = requests.post("https://api.resend.com/emails", json=body, timeout=60,
                          headers={"Authorization": f"Bearer {config.RESEND_API_KEY}"})
        if r.status_code >= 300:
            raise RuntimeError(f"Resend {r.status_code}: {r.text[:300]}")
    else:
        raise RuntimeError("Email is switched off (MAIL_MODE).")


def _html(paragraphs: list[str], button: tuple[str, str] | None = None, footer: str = "") -> str:
    """A plain, readable email body. paragraphs are already escaped."""
    ps = "".join(f'<p style="margin:0 0 14px">{p}</p>' for p in paragraphs)
    btn = (f'<p style="margin:22px 0"><a href="{html.escape(button[1])}" style="background:#e3f57a;color:#111;'
           f'border:1px solid #111;padding:12px 20px;text-decoration:none;font-family:monospace">{html.escape(button[0])}</a></p>'
           if button else "")
    foot = f'<p style="margin:28px 0 0;color:#5c5c5c;font-size:13px">{footer}</p>' if footer else ""
    return (f'<div style="max-width:560px;font:16px/1.5 Helvetica,Arial,sans-serif;color:#111">'
            f'<p style="font-family:Georgia,serif;font-size:22px;margin:0 0 18px">The Social Times</p>{ps}{btn}{foot}</div>')


# ------------------------------------------------------------------- invites ----
def can_invite(recipient: dict) -> bool:
    last = recipient.get("invited_at")
    return not last or datetime.now(timezone.utc) - parse_dt(last) >= INVITE_EVERY


def invite(recipient: dict) -> None:
    """The "do you want this magazine?" email. Only after "Yes" does the address receive issues."""
    mag, user, lang = _owner(recipient)
    who = user.get("name") or tr(lang, "Someone")
    url = _link("confirm", recipient["token"])
    first = tr(lang, "{who} would like to send you their printed magazine “{title}”.", who=who, title=mag["title"])
    about = tr(lang, "It is made from the Instagram posts of people they care about, and arrives as a PDF you can read or print.")
    ask = tr(lang, "Do you want to receive it?")
    yes = tr(lang, "Yes, send it to me")
    ignore = tr(lang, "If you don't want it, ignore this email: you won't hear from us again.")
    text = f"{first}\n\n{about}\n\n{ask}\n{yes}: {url}\n\n{ignore}\n"
    body = _html([html.escape(first), html.escape(about), html.escape(ask)], (yes, url), html.escape(ignore))
    deliver(recipient["email"], tr(lang, "Would you like to receive “{title}”?", title=mag["title"]), text, body)
    ex("UPDATE mail_recipients SET invited_at=? WHERE id=?", (now_iso(), recipient["id"]))


# -------------------------------------------------------------------- issues ----
def pdf_filename(title: str, number: int) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", title).strip("_") + f"_No{number}.pdf"


def send_issue(issue_id: int, only_new: bool = True) -> dict:
    """Email an issue to every confirmed address of its magazine (only_new: those that haven't had it yet).
    One address failing doesn't stop the others; every attempt is recorded in issue_mails."""
    with _send_lock:
        issue = q1("SELECT * FROM issues WHERE id=? AND pdf_file IS NOT NULL", (issue_id,))
        if not issue:
            return {"sent": 0, "failed": 0}
        mag = q1("SELECT * FROM magazines WHERE id=?", (issue["magazine_id"],))
        user = q1("SELECT * FROM users WHERE id=?", (mag["user_id"],))
        lang = user.get("lang") or "en"
        who = user.get("name") or tr(lang, "Someone")
        rows = q("SELECT * FROM mail_recipients WHERE magazine_id=? AND status='active' ORDER BY id", (mag["id"],))
        if only_new:
            done = {r["recipient_id"] for r in q("SELECT recipient_id FROM issue_mails WHERE issue_id=? AND error IS NULL", (issue_id,))}
            rows = [r for r in rows if r["id"] not in done]
        if not rows:
            return {"sent": 0, "failed": 0}

        pdf = (config.ISSUE_DIR / issue["pdf_file"]).read_bytes()
        attach = len(pdf) <= config.MAIL_MAX_ATTACH_MB * 1024 * 1024
        subject = tr(lang, "{title} No. {n}", title=mag["title"], n=issue["number"])
        intro = tr(lang, "Here is the new issue of “{title}”, sent to you by {who}.", title=mag["title"], who=who)
        why = tr(lang, "You receive this because you confirmed that you want this magazine.")
        sent = failed = 0
        for r in rows:
            unsub = _link("unsubscribe", r["token"])
            foot_text = f"{why}\n{tr(lang, 'Unsubscribe')}: {unsub}"
            foot_html = f'{html.escape(why)} <a href="{html.escape(unsub)}" style="color:#5c5c5c">{html.escape(tr(lang, "Unsubscribe"))}</a>'
            if attach:
                note = tr(lang, "The magazine is attached as a PDF.")
                text, body = f"{intro}\n\n{note}\n\n{foot_text}\n", _html([html.escape(intro), html.escape(note)], None, foot_html)
            else:
                url = base_url() + links.sign(f"/api/issues/{issue_id}/pdf", days=31)
                label = tr(lang, "Download the magazine (PDF)")
                note = tr(lang, "The link works for 30 days.")
                text = f"{intro}\n\n{label}: {url}\n{note}\n\n{foot_text}\n"
                body = _html([html.escape(intro), html.escape(note)], (label, url), foot_html)
            try:
                deliver(r["email"], subject, text, body,
                        (pdf_filename(mag["title"], issue["number"]), pdf) if attach else None, unsub)
                ex("INSERT INTO issue_mails(issue_id, recipient_id, sent_at) VALUES (?,?,?)", (issue_id, r["id"], now_iso()))
                sent += 1
            except Exception as e:
                log.warning("mailing issue %s to recipient %s failed: %s", issue_id, r["id"], e)
                ex("INSERT INTO issue_mails(issue_id, recipient_id, sent_at, error) VALUES (?,?,?,?)",
                   (issue_id, r["id"], now_iso(), str(e)[:300]))
                failed += 1
        return {"sent": sent, "failed": failed}


def send_issue_later(issue_id: int) -> None:
    """After printing: send in the background, so printing doesn't wait for the mail server."""
    def run():
        try:
            n = send_issue(issue_id)
            if n["sent"] or n["failed"]:
                log.info("issue %s mailed: %s", issue_id, n)
        except Exception:
            log.exception("mailing issue %s failed", issue_id)
    threading.Thread(target=run, name=f"mail-issue-{issue_id}", daemon=True).start()


# ------------------------------------------------------ confirm / unsubscribe ----
def page(lang: str, title: str, body: str) -> str:
    """The small pages behind the links in the emails (no login, so no app around them)."""
    return (f'<!doctype html><html lang="{lang}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<meta name="robots" content="noindex"><title>{html.escape(title)}</title><style>'
            'body{margin:0;background:#fbfbf9;color:#111;font:17px/1.5 Helvetica,Arial,sans-serif}'
            'main{max-width:34rem;margin:12vh auto;padding:0 1.5rem}.brand{font:26px Georgia,serif;margin:0 0 2rem}'
            'h1{font:400 1.5rem/1.25 monospace;margin:0 0 1.5rem}button{font:15px monospace;background:#e3f57a;color:#111;'
            'border:1px solid #111;padding:.8rem 1.3rem;cursor:pointer}button:hover{background:#d6ec55}'
            f'</style></head><body><main><p class="brand">The Social Times</p>{body}</main></body></html>')


def by_token(token: str) -> tuple[dict | None, dict | None, str]:
    r = q1("SELECT * FROM mail_recipients WHERE token=?", (token,))
    if not r:
        return None, None, "en"
    mag, _, lang = _owner(r)
    return r, mag, lang


def confirm(r: dict) -> None:
    if r["status"] != "active":
        ex("UPDATE mail_recipients SET status='active', confirmed_at=? WHERE id=?", (now_iso(), r["id"]))


def unsubscribe(r: dict) -> None:
    ex("UPDATE mail_recipients SET status='unsubscribed' WHERE id=?", (r["id"],))


def recipient_public(r: dict) -> dict:
    return {"id": r["id"], "email": r["email"], "status": r["status"], "created_at": r["created_at"],
            "confirmed_at": r["confirmed_at"], "can_invite": r["status"] == "pending" and can_invite(r)}


def counts(mag_id: int) -> dict:
    rows = q("SELECT status, COUNT(*) n FROM mail_recipients WHERE magazine_id=? GROUP BY status", (mag_id,))
    c = {r["status"]: r["n"] for r in rows}
    return {"active": c.get("active", 0), "pending": c.get("pending", 0)}


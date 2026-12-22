"""Sends the two kinds of email Verity needs: address confirmations and password resets."""

import asyncio
import smtplib
import ssl
from concurrent.futures import ThreadPoolExecutor
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from typing import Protocol

from .config import Settings

SMTP_TIMEOUT_S = 10
MAX_AT_ONCE = 8  # emails being sent; more wait for their turn


class MailError(RuntimeError):
    """The mail server refused the message or could not be reached."""


class Mailer(Protocol):
    async def send(self, to: str, subject: str, text: str) -> None:
        """Send one plain-text message. Raises MailError."""
        ...


class SmtpMailer:
    def __init__(self, s: Settings):
        self.s = s
        # Threads of its own: a mail server that does not answer keeps one busy for seconds, and
        # the shared ones also do the SQLite queries of every page.
        self.threads = ThreadPoolExecutor(MAX_AT_ONCE, thread_name_prefix="smtp")

    async def send(self, to: str, subject: str, text: str) -> None:
        message = EmailMessage()
        message["From"] = self.s.email_from
        message["To"] = to
        message["Subject"] = subject
        message["Date"] = formatdate()
        message["Message-ID"] = make_msgid(domain=self.s.email_from.rpartition("@")[2].strip("> "))
        message.set_content(text)
        try:
            loop = asyncio.get_running_loop()
            await loop.run_in_executor(self.threads, self._deliver, message)
        except (OSError, smtplib.SMTPException) as e:  # OSError covers timeouts and TLS
            # The class only: an SMTP error text can contain the recipient's address.
            raise MailError(type(e).__name__) from None

    def _deliver(self, message: EmailMessage) -> None:
        s = self.s
        context = ssl.create_default_context()
        if s.smtp_security == "tls":
            server = smtplib.SMTP_SSL(
                s.smtp_host, s.smtp_port, timeout=SMTP_TIMEOUT_S, context=context
            )
        else:
            server = smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=SMTP_TIMEOUT_S)
        with server:
            if s.smtp_security == "starttls":
                server.starttls(context=context)
            if s.smtp_user:
                server.login(s.smtp_user, s.smtp_password)
            server.send_message(message)

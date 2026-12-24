"""Send invitation emails through any SMTP service."""

import asyncio
import logging
import smtplib
import ssl
from dataclasses import dataclass, field
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

log = logging.getLogger("heimdall")

LOCAL = ("127.0.0.1", "localhost", "::1")
TIMEOUT_S = 15


@dataclass(frozen=True)
class MailSettings:
    host: str
    port: int
    username: str
    password: str = field(repr=False)
    sender: str


def _one_line(text: str) -> str:
    return " ".join(text.split())


class Mailer:
    def __init__(self, settings: MailSettings, site: str) -> None:
        self._settings = settings
        self._site = site

    async def invite(self, to: str, workspace: str, role: str, inviter: str | None) -> bool:
        """Whether the mail service accepted the message. Never raises: the invitation stands."""
        try:
            await asyncio.to_thread(self._send, self._write(to, workspace, role, inviter), to)
        except (OSError, smtplib.SMTPException, ValueError, LookupError, AttributeError) as exc:
            # The address is personal data, so it is not logged.
            log.warning("an invitation email was not sent: %s", type(exc).__name__)
            return False
        return True

    def _write(self, to: str, workspace: str, role: str, inviter: str | None) -> EmailMessage:
        who = f"{inviter} has invited you" if inviter else "You have been invited"
        message = EmailMessage()
        message["Subject"] = "You have been invited to a Heimdall workspace"
        message["From"] = self._settings.sender
        message["To"] = to
        message["Date"] = formatdate()
        message["Message-ID"] = make_msgid(domain=self._settings.sender.rpartition("@")[2])
        article = "an" if role[0] in "ao" else "a"
        message.set_content(
            f'{who} to join the workspace "{_one_line(workspace)}" as {article} {role}.\n\n'
            f"To accept, sign in with Google as {to}:\n{self._site}/workspaces\n\n"
            "The invitation lasts 7 days. If you did not expect it, you can ignore it.\n"
        )
        return message

    def _send(self, message: EmailMessage, to: str) -> None:
        ours = self._settings
        secure = ssl.create_default_context()
        if ours.port == 465:
            server: smtplib.SMTP = smtplib.SMTP_SSL(
                ours.host, ours.port, timeout=TIMEOUT_S, context=secure
            )
        else:
            server = smtplib.SMTP(ours.host, ours.port, timeout=TIMEOUT_S)
        with server:
            if ours.port != 465 and ours.host not in LOCAL:
                server.starttls(context=secure)  # raises rather than send in the clear
            if ours.username:
                server.login(ours.username, ours.password)
            server.send_message(message, to_addrs=[to])  # whatever the header may decode to

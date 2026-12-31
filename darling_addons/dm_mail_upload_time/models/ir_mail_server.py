from odoo import models

UPLOAD_TIMEOUT = 300  # seconds


class IrMail_Server(models.Model):
    _inherit = "ir.mail_server"

    def _connect__(self, *args, **kwargs):  # noqa: PLW3201
        """Give one email up to five minutes to upload.

        Odoo opens the connection with a 60-second timeout, and Python applies
        it to the whole upload of a message. Google's relay takes about 0.2 MB
        per second, so a 7 MB PDF (10 MB once encoded) needs about 60 seconds.
        A timeout leaves the email in error, and Odoo does not try it again.

        Connecting keeps the short timeout, so a dead server still fails fast.
        Keep this below limit_time_real_cron (900), which stops the mail job.
        """
        connection = super()._connect__(*args, **kwargs)
        sock = getattr(connection, "sock", None)
        if sock:
            sock.settimeout(UPLOAD_TIMEOUT)
        return connection

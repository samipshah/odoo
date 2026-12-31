from unittest.mock import MagicMock, patch

from odoo.tests import TransactionCase, tagged

from ..models.ir_mail_server import UPLOAD_TIMEOUT


@tagged("post_install", "-at_install")
class TestUploadTime(TransactionCase):
    def test_connection_gets_long_upload_timeout(self):
        servers = self.env["ir.mail_server"]
        smtp = MagicMock()
        with (
            patch.object(type(servers), "_disable_send", lambda self: False),
            patch("odoo.addons.base.models.ir_mail_server.smtplib.SMTP", return_value=smtp),
        ):
            connection = servers._connect__(host="localhost", port=25, encryption="none")
        self.assertIs(connection, smtp)
        smtp.sock.settimeout.assert_called_with(UPLOAD_TIMEOUT)

    def test_no_connection_in_test_mode(self):
        self.assertIsNone(self.env["ir.mail_server"]._connect__(host="localhost"))

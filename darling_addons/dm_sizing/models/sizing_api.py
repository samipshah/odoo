"""The connection to the sizing software and to the datasheet printer.

Odoo calls the sizing function directly and not through its public web address, so
the request never crosses the internet and nobody signs in with Google. AWS checks
the role of this server; the headers name the person who is signed in to Odoo.
"""
import base64
import datetime
import hashlib
import hmac
import io
import json
import logging
import time
from urllib.parse import quote

import requests
from PIL import Image

from odoo import api, models
from odoo.exceptions import UserError
from odoo.tools.binary import BinaryBytes

_logger = logging.getLogger(__name__)

METADATA = "http://169.254.169.254/latest"
LIST_SECONDS = 600
_credentials = {}
_lists = {}


def _role_credentials():
    """The temporary keys AWS gives this server. No key is stored anywhere."""
    if _credentials.get("until", 0) > time.time():
        return _credentials
    token = requests.put(f"{METADATA}/api/token", headers={"X-aws-ec2-metadata-token-ttl-seconds": "60"}, timeout=2)
    token.raise_for_status()
    headers = {"X-aws-ec2-metadata-token": token.text}
    path = f"{METADATA}/meta-data/iam/security-credentials/"
    role = requests.get(path, headers=headers, timeout=2).text.strip()
    data = requests.get(path + role, headers=headers, timeout=2).json()
    _credentials.update(key=data["AccessKeyId"], secret=data["SecretAccessKey"], token=data["Token"], until=time.time() + 300)
    return _credentials


def _sign(region, host, path, body, credentials, now):
    """AWS Signature Version 4 for one Lambda call. The Odoo image has no boto3."""
    stamp, day = now.strftime("%Y%m%dT%H%M%SZ"), now.strftime("%Y%m%d")
    headers = {"host": host, "x-amz-date": stamp, "x-amz-security-token": credentials["token"]}
    names = ";".join(sorted(headers))
    canonical = "\n".join([
        "POST", quote(path, safe="/"), "",
        *(f"{name}:{headers[name]}" for name in sorted(headers)), "",
        names, hashlib.sha256(body).hexdigest(),
    ])
    scope = f"{day}/{region}/lambda/aws4_request"
    text = "\n".join(["AWS4-HMAC-SHA256", stamp, scope, hashlib.sha256(canonical.encode()).hexdigest()])
    key = ("AWS4" + credentials["secret"]).encode()
    for part in (day, region, "lambda", "aws4_request"):
        key = hmac.new(key, part.encode(), hashlib.sha256).digest()
    signature = hmac.new(key, text.encode(), hashlib.sha256).hexdigest()
    headers["authorization"] = (
        f"AWS4-HMAC-SHA256 Credential={credentials['key']}/{scope}, SignedHeaders={names}, Signature={signature}")
    return headers


class DmSizingApi(models.AbstractModel):
    _name = "dm.sizing.api"
    _description = "Connection to the Sizing Software"

    @api.model
    def _call(self, method, request, missing=None):
        """Call one method of the sizing software, such as SteamSRVSizing/GetSteamSRVData.

        ``missing`` is the answer when the software knows no such thing.
        """
        get = self.env["ir.config_parameter"].sudo().get_str
        function, region = get("dm_sizing.function"), get("dm_sizing.region")
        if not function or not region:
            raise UserError(self.env._("Odoo is not connected to the sizing software. Ask your administrator."))
        user = self.env.user
        event = {
            "path": method if method.startswith("/") else f"/twirp/communication.{method}",
            "httpMethod": "POST",
            "headers": {
                "Content-Type": "application/json",
                "X-Odoo-User-Id": str(user.id),
                "X-Odoo-Email": (user.email or user.login or "").encode("ascii", "ignore").decode(),
                "X-Odoo-Name": quote(user.name or ""),
            },
            "body": json.dumps(request),
            "requestContext": {"apiId": "odoo-private"},
        }
        body = json.dumps(event).encode()
        host, path = f"lambda.{region}.amazonaws.com", f"/2015-03-31/functions/{function}/invocations"
        try:
            headers = _sign(region, host, path, body, _role_credentials(), datetime.datetime.now(datetime.timezone.utc))
            reply = requests.post(f"https://{host}{path}", data=body, headers=headers, timeout=35)
            reply.raise_for_status()
            result = reply.json()
        except (requests.RequestException, ValueError, KeyError) as error:
            _logger.warning("Sizing software: %s failed: %s", method, error)
            raise UserError(self.env._("The sizing software does not answer. Try again in a minute.")) from error
        if result.get("statusCode") == 200:
            return json.loads(result["body"])
        if result.get("statusCode") == 404 and missing is not None:
            return missing
        if "statusCode" not in result:
            # The program stopped. Its message is for a programmer.
            _logger.error("Sizing software: %s crashed: %s", method, result.get("errorMessage"))
            raise UserError(self.env._("The sizing software cannot calculate these values. Check the pressure and the temperature."))
        text = str(result.get("body") or "")
        try:
            text = json.loads(text).get("msg") or text
        except ValueError:
            pass
        _logger.warning("Sizing software: %s refused: %s", method, text)
        raise UserError(self.env._("The sizing software says: %s", text.strip()))

    @api.model
    def _list(self, method, request=None):
        """A list of the sizing software. Kept in memory for ten minutes, never in the database."""
        key = (self.env.cr.dbname, method, json.dumps(request or {}))
        until, value = _lists.get(key, (0, {}))
        if until < time.time():
            try:
                value, until = self._call(method, request or {}), time.time() + LIST_SECONDS
            except UserError:
                # A form must open when the software is down. Show the last known list.
                until = time.time() + 30
            _lists[key] = (until, value)
        return value

    @api.model
    def _fluids(self, kind):
        if kind == "gas":
            return {g["name"]: g for g in self._list("GasSRVSizing/ListOfGases").get("gas", [])}
        return {l["name"]: l for l in self._list("LiquidSRVSizing/ListOfLiquids").get("liquid", [])}

    @api.model
    def _print(self, kind, props):
        """The datasheet as PDF, printed with the design of the sizing software."""
        url = self.env["ir.config_parameter"].sudo().get_str("dm_sizing.printer_url")
        if not url:
            raise UserError(self.env._("The datasheet printer is not connected. Ask your administrator."))
        try:
            reply = requests.post(f"{url}/{kind}", json=props, timeout=60)
            reply.raise_for_status()
        except requests.RequestException as error:
            _logger.warning("Datasheet printer: %s", error)
            raise UserError(self.env._("Odoo cannot print the datasheet. Try again in a minute.")) from error
        return reply.content

    @api.model
    def _drawing(self, valve_type, bonnet, model):
        """The drawing that the datasheet shows for this valve, or False. A missing picture must not stop the work."""
        url = self.env["ir.config_parameter"].sudo().get_str("dm_sizing.printer_url")
        if not url or not (bonnet or valve_type == "TRV"):
            return False
        params = {"type": valve_type, "bonnet": bonnet or "", "model": model or ""}
        key = (self.env.cr.dbname, "drawing", *params.values())
        until, image = _lists.get(key, (0, False))
        if until < time.time():
            try:
                reply = requests.get(f"{url}/image", params=params, timeout=5)
                reply.raise_for_status()
                # The drawing is black on nothing, and the dark theme would hide it.
                drawing = Image.open(io.BytesIO(reply.content)).convert("RGBA")
                paper = Image.new("RGBA", drawing.size, "white")
                paper.alpha_composite(drawing)
                file = io.BytesIO()
                paper.convert("RGB").save(file, "PNG")
                image, until = BinaryBytes(file.getvalue()), time.time() + LIST_SECONDS
            except (requests.RequestException, OSError) as error:
                _logger.warning("Datasheet printer: no drawing for %s: %s", params, error)
                image, until = False, time.time() + 30
            _lists[key] = (until, image)
        return image

    @api.model
    def _spring(self, orifice, pressure):
        """The spring code for an orifice and a set pressure in kg/cm2, or "" if there is none."""
        key = (self.env.cr.dbname, "spring", orifice, round(pressure, 4))
        until, value = _lists.get(key, (0, ""))
        if until < time.time():
            answer = self._call("/private/spring", {"orifice_code": orifice, "pressure_kg_per_cm2": pressure}, missing={})
            value = "".join(answer.get("spring_code", "").split())
            _lists[key] = (time.time() + LIST_SECONDS, value)
        return value

    @api.model
    def _saved_pdf(self, reference):
        url = self._call("DatasheetRecords/GetDatasheetPdfUrl", reference)["url"]
        try:
            reply = requests.get(url, timeout=30)
            reply.raise_for_status()
        except requests.RequestException as error:
            _logger.warning("Sizing software: no file for %s: %s", reference, error)
            raise UserError(self.env._("Odoo cannot get the datasheet from the sizing software. Try again in a minute.")) from error
        return reply.content

    @api.model
    def _record(self, kind, record, pdf):
        """Save the datasheet in the sizing software, beside the ones made there."""
        name = {"steam": "Steam", "gas": "Gas", "liquid": "Liquid"}[kind]
        return self._call(f"{name}SRVSizing/Record{name}SRVData", {**record, "pdfbytes": base64.b64encode(pdf).decode()})

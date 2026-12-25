from . import models


def _dm_3way_post_init(env):
    """om_account_3way_match may have matched existing by-weight bills in pieces: match them again in kg."""
    lines = env["account.move.line"].search([
        ("move_id.move_type", "=", "in_invoice"), ("purchase_line_id.dm_by_weight", "=", True)])
    env.add_to_compute(lines._fields["om_match_state"], lines)
    env.add_to_compute(env["account.move"]._fields["om_release_state"], lines.move_id)
    lines.flush_recordset(["om_match_state"])
    lines.move_id.flush_recordset(["om_release_state"])

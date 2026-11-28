from . import models


def _account_cleartax_post_init(env):
    """ Put a neutralized database in demo mode: its documents are never sent to ClearTax. """
    if env['ir.config_parameter'].sudo().get_bool('database.is_neutralized'):
        env['ir.config_parameter'].sudo().set_str('account_cleartax.edi_mode', 'demo')

# Part of Odoo. See LICENSE file for full copyright and licensing details.
{
    'name': 'AI Artifacts',
    'category': 'Hidden',
    'summary': 'Keep large AI payloads outside conversation history',
    'depends': ['ai'],
    'data': [
        'security/ir.access.csv',
        'data/ir_config_parameter_data.xml',
        'data/ir_actions_server_data.xml',
    ],
    'auto_install': True,
    'author': 'Odoo S.A.',
    'license': 'OEEL-1',
}

INSERT INTO ir_config_parameter (key, value)
     VALUES ('account_cleartax.edi_mode', 'demo')
ON CONFLICT (key) DO UPDATE
        SET VALUE = 'demo';

-- The copy is not the company ClearTax knows: no credentials, and an identifier of its own on first use.
UPDATE res_company
   SET cleartax_uuid = NULL,
       cleartax_client_secret = NULL,
       cleartax_access_token = NULL,
       cleartax_token_valid_till = NULL;

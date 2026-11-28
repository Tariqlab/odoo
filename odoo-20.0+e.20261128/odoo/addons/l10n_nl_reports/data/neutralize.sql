INSERT INTO ir_config_parameter (key, value)
     VALUES ('l10n_nl_reports.sbr_mode', 'test')
ON CONFLICT (key) DO UPDATE
        SET value = 'test';

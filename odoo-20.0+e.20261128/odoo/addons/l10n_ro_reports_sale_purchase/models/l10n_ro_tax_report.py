import io
from datetime import datetime

import xlsxwriter
from odoo import models
from odoo.tools import SQL, get_lang


class L10nRoTaxReportHandler(models.AbstractModel):
    _name = "l10n_ro.tax.report.handler"
    _inherit = "account.report.custom.handler"
    _description = "Romanian Tax Report Handler"

    def _custom_options_initializer(self, report, options, previous_options):
        super()._custom_options_initializer(report, options, previous_options=previous_options)
        options["buttons"].append({
            "name": self.env._("Journal XLSX"),
            "sequence": 21,
            "action": "export_file",
            "action_param": "ro_export_to_xlsx",
            "file_export_type": self.env._("XLSX"),
            "always_show": True,
        })
        options["reverse_charge_tax_ids"] = self._get_reverse_charge_tax_ids()

    def _report_engine_ro_purchase_tax(self, options, date_scope, formulas_dict, current_groupby, warnings=None):
        return self.l10n_ro_tax_report_engine_common(options, "purchase", formulas_dict, current_groupby)

    def _report_engine_ro_sale_tax(self, options, date_scope, formulas_dict, current_groupby, warnings=None):
        return self.l10n_ro_tax_report_engine_common(options, "sale", formulas_dict, current_groupby)

    def l10n_ro_tax_report_engine_common(self, options, tax_type_use, formulas_dict, current_groupby):
        report = self.env["account.report"].browse(options["report_id"])
        if current_groupby:
            report._check_groupby_fields([current_groupby])

        all_rows = self._collect_all_rows(report, options, tax_type_use)

        if not current_groupby:
            result = {
                "tax_amount": sum(r["tax_amount"] for r in all_rows),
                "base_amount": sum(r["base_amount"] for r in all_rows),
                "journal_name": None,
                "invoice_date": None,
                "partner_name": None,
                "partner_vat": None,
                "has_sublines": bool(all_rows),
            }
        else:
            result = [
                (row["move_id"], {
                    "tax_amount": row["tax_amount"],
                    "base_amount": row["base_amount"],
                    "journal_name": row["journal_name"],
                    "invoice_date": row["date"],
                    "partner_name": row["partner_name"],
                    "partner_vat": row["partner_vat"],
                    "has_sublines": False,
                })
                for row in all_rows
            ]

        return {expressions: result for expressions in formulas_dict.values()}

    def _collect_all_rows(self, report, options, tax_type_use):
        raw_moves = self._query_moves(report, options, tax_type_use)
        breakdowns = self._query_tax_breakdown_by_move([row["move_id"] for row in raw_moves], tax_type_use)

        regular_rows = self._get_regular_rows(options, raw_moves, breakdowns)
        caba_rows = self._get_caba_rows(report, options, tax_type_use, raw_moves, breakdowns)
        reverse_charge_rows = self._get_reverse_charge_rows(options, tax_type_use)
        return regular_rows + caba_rows + reverse_charge_rows

    def _get_regular_rows(self, options, raw_moves, breakdowns):
        """Build rows for standard (non-CABA, non-reverse-charge) moves."""
        rows = [
            self._format_move_row(raw, breakdowns.get(raw["move_id"], {}))
            for raw in raw_moves if not raw["origin_id"]
        ]
        self._adjust_reverse_charge_tax_amounts(rows, options)
        return rows

    def _get_caba_rows(self, report, options, tax_type_use, raw_moves, breakdowns):
        """Build rows for Cash Basis Accounting (CABA) moves.

        Two types of CABA entries:
        - Paid origins: Shows exigible/non-exigible split.
        - Unpaid origins: Shows only non-exigible amounts.
        """
        raw_payments = [raw for raw in raw_moves if raw["origin_id"]]

        paid_origin_ids = {row["origin_id"] for row in raw_payments if row.get("origin_id")}

        payment_info = self._query_payment_details([raw["move_id"] for raw in raw_payments])

        origins_with_payments = set()
        for raw in raw_payments:
            origins_with_payments.add(raw["origin_id"] or raw["move_id"])

        raw_open_origins = self._query_open_caba_origins(report, options, tax_type_use)
        open_origin_ids = {raw["id"] for raw in raw_open_origins}
        raw_unpaid_origins = [raw for raw in raw_open_origins if raw["id"] not in origins_with_payments]

        all_origin_ids = paid_origin_ids | open_origin_ids
        origin_totals = self._query_origin_totals(all_origin_ids, options, tax_type_use)

        remaining_base = {origin_id: vals["remaining_base_start"] for origin_id, vals in origin_totals.items()}
        remaining_tax = {origin_id: vals["remaining_tax_start"] for origin_id, vals in origin_totals.items()}

        # --- Paid origin rows (invoices that received payments in the period) ---
        paid_rows = []
        for raw in raw_payments:
            origin_id = raw["origin_id"] or raw["move_id"]

            line_breakdown = breakdowns.get(raw["move_id"], {})
            pay_detail = payment_info.get(raw["move_id"], {})
            origin = origin_totals.get(origin_id, {})

            exig_base = raw["base_amount"]
            exig_tax = raw["tax_amount"]

            remaining_base[origin_id] = remaining_base.get(origin_id, 0.0) - exig_base
            remaining_tax[origin_id] = remaining_tax.get(origin_id, 0.0) - exig_tax
            if origin_id not in open_origin_ids:
                remaining_base[origin_id] = 0.0
                remaining_tax[origin_id] = 0.0

            paid_rows.append(self._format_move_row(
                raw, line_breakdown,
                extra={
                    "is_caba": True,
                    "origin_id": origin_id,
                    "payment_name": pay_detail.get("payment_name", ""),
                    "payment_date": pay_detail.get("payment_date"),
                    "document_total": origin.get("document_total", 0.0),
                    "exig_base": exig_base,
                    "exig_tax": exig_tax,
                    "neexig_base": remaining_base[origin_id],
                    "neexig_tax": remaining_tax[origin_id],
                },
            ))

        # --- Unpaid origin rows (invoices with no payments in the period) ---
        unpaid_rows = []
        for raw in raw_unpaid_origins:
            origin = origin_totals.get(raw["id"], {})
            neexig_base = origin.get("remaining_base_end", 0.0)
            neexig_tax = origin.get("remaining_tax_end", 0.0)

            unpaid_rows.append({
                "move_id": raw["id"],
                "move_name": raw["name"],
                "date": raw["date"],
                "origin_id": raw["id"],
                "caba_date": raw["date"],
                "move_type": raw["move_type"],
                "journal_name": raw["journal_name"] or "",
                "partner_name": raw["partner_name"] or "",
                "partner_vat": raw["partner_vat"] or "",
                "is_caba": True,
                "is_reverse_charge": False,
                "tax_amount": 0,
                "base_amount": 0,
                "document_total": origin.get("document_total", 0.0),
                "exig_base": 0.0,
                "exig_tax": 0.0,
                "neexig_base": neexig_base,
                "neexig_tax": neexig_tax,
                "tag_breakdown": {},
            })

        return paid_rows + unpaid_rows

    def _get_reverse_charge_rows(self, options, tax_type_use):
        """Build rows for reverse-charge purchase moves (sale report only).

        Reverse-charge invoices appear on the sale journal with negative tax
        repartition lines. The base and tax amounts are extracted from the
        per-tax breakdown.
        """
        if tax_type_use != "sale":
            return []

        raw_rows = self._query_reverse_charge_moves(options)
        if not raw_rows:
            return []

        move_ids = [row["move_id"] for row in raw_rows]
        breakdowns = self._query_tax_breakdown_by_move(move_ids, "purchase")

        rows = []
        for raw in raw_rows:
            breakdown = breakdowns.get(raw["move_id"], {})
            rows.append(self._format_move_row(
                raw, breakdown,
                extra={
                    "is_reverse_charge": True,
                    "tax_amount": -sum(v for (_, t), v in breakdown.items() if t == "tax_negative"),
                    "document_total": raw["base_amount"],
                },
            ))
        return rows

    def _tax_grid_tag_sql(self, aml_alias):
        """Whether a journal item carries a tax grid tag."""
        return SQL(
            """EXISTS (
                SELECT 1
                  FROM account_account_tag_account_move_line_rel ttr
                  JOIN account_account_tag tag
                    ON tag.id = ttr.account_account_tag_id
                   AND tag.applicability = 'taxes'
                 WHERE ttr.account_move_line_id = %s
            )""",
            SQL.identifier(aml_alias, "id"),
        )

    def _query_moves(self, report, options, tax_type_use):
        """Fetch aggregated tax and base amounts per move, cash basis included."""
        domain = ["|", ("tax_line_id.type_tax_use", "=", tax_type_use), ("tax_ids.type_tax_use", "=", tax_type_use), *self.env["account.move.line"]._get_tax_exigible_domain()]
        query = report._get_report_query(options, "strict_range", domain=domain)
        lang = self.env.user.lang or get_lang(self.env).code
        self_lang = self.with_context(lang=lang)
        origin_journal_name = self_lang.env["account.journal"]._field_to_sql("oj", "name")
        account_journal_name = self_lang.env["account.journal"]._field_to_sql("aj", "name")
        sign = -1 if tax_type_use == "sale" else 1

        self.env.cr.execute(SQL(
            """
            SELECT
                am.id                                    AS move_id,
                am.tax_cash_basis_origin_move_id         AS origin_id,
                am.date                                  AS caba_date,
                COALESCE(origin.name, am.name)           AS move_name,
                COALESCE(origin.date, am.date)           AS date,
                COALESCE(origin.move_type, am.move_type) AS move_type,
                COALESCE(%(origin_journal_name)s, %(account_journal_name)s) AS journal_name,
                COALESCE(op.name, rp.name)               AS partner_name,
                COALESCE(op.vat,  rp.vat)                AS partner_vat,
                %(sign)s
                    * SUM(CASE WHEN account_move_line.tax_line_id IS NOT NULL
                                     AND %(has_tax_grid_tag)s
                                    THEN account_move_line.balance ELSE 0 END) AS tax_amount,
                %(sign)s
                    * SUM(CASE WHEN account_move_line.tax_line_id IS NULL
                                    THEN account_move_line.balance ELSE 0 END) AS base_amount
            FROM %(table_references)s
            JOIN account_move am          ON am.id = account_move_line.move_id
            JOIN account_journal aj       ON aj.id = am.journal_id
            LEFT JOIN res_partner rp      ON rp.id = am.partner_id
            LEFT JOIN account_move origin ON origin.id = am.tax_cash_basis_origin_move_id
            LEFT JOIN account_journal oj  ON oj.id = origin.journal_id
            LEFT JOIN res_partner op      ON op.id = origin.partner_id
            WHERE %(search_condition)s
            GROUP BY am.id, am.name, am.date, am.move_type,
                     am.tax_cash_basis_origin_move_id,
                     origin.id, origin.name, origin.date, origin.move_type,
                     %(origin_journal_name)s, %(account_journal_name)s,
                     rp.name, rp.vat, op.name, op.vat
            ORDER BY COALESCE(origin.date, am.date), COALESCE(origin.id, am.id), am.date, am.id
            """,
            table_references=query.from_clause,
            search_condition=query.where_clause,
            origin_journal_name=origin_journal_name,
            account_journal_name=account_journal_name,
            sign=sign,
            has_tax_grid_tag=self._tax_grid_tag_sql("account_move_line"),
        ))
        return self.env.cr.dictfetchall()

    def _query_payment_details(self, caba_move_ids):
        """Fetch the name and date of what settled each CABA entry."""
        if not caba_move_ids:
            return {}

        self.env.cr.execute(SQL(
            """
            SELECT
                caba.id                               AS move_id,
                COALESCE(pay.name, pay_move.name, '') AS payment_name,
                pay_move.date                         AS payment_date
            FROM account_move caba
            JOIN account_partial_reconcile partial
              ON partial.id = caba.tax_cash_basis_rec_id
            LEFT JOIN account_move_line debit_aml
                   ON debit_aml.id = partial.debit_move_id
            LEFT JOIN account_move_line credit_aml
                   ON credit_aml.id = partial.credit_move_id
            LEFT JOIN account_move pay_move
                   ON pay_move.id = CASE
                        WHEN debit_aml.move_id = caba.tax_cash_basis_origin_move_id
                        THEN credit_aml.move_id
                        ELSE debit_aml.move_id
                      END
            LEFT JOIN account_payment pay
                   ON pay.move_id = pay_move.id
            WHERE caba.id IN %(caba_move_ids)s
            """,
            caba_move_ids=tuple(caba_move_ids),
        ))
        return {row["move_id"]: row for row in self.env.cr.dictfetchall()}

    def _query_origin_totals(self, origin_ids, options, tax_type_use):
        """Compute base and tax of each origin invoice, and the part already exigible.

        For each origin:
        - document_total: the signed invoice total (negative for refunds).
        - remaining_*_start: what was still not exigible when the period
          started, that is the invoice totals minus what the cash basis entries
          posted before it already booked.
        - remaining_*_end: what is still not exigible once the period is over,
          which is what an origin carried over from an earlier period reports.

        Every line is taken with its own sign: a line going against the
        invoice, such as a deducted down payment, lowers it.
        """
        if not origin_ids:
            return {}

        date_from = options["date"]["date_from"]
        date_to = options["date"]["date_to"]

        self.env.cr.execute(SQL(
            """
            SELECT
                l.origin_id,
                l.move_type,
                l.document_total,
                COALESCE(SUM(l.amount) FILTER (
                    WHERE NOT l.is_tax
                      AND (l.is_origin OR l.is_prior)), 0)                     AS remaining_base_start,
                COALESCE(SUM(l.amount) FILTER (
                    WHERE NOT l.is_tax), 0)                                    AS remaining_base_end,
                COALESCE(SUM(l.amount) FILTER (
                    WHERE l.is_tax AND (l.is_origin OR l.is_exigible)
                      AND (l.is_origin OR l.is_prior)), 0)                     AS remaining_tax_start,
                COALESCE(SUM(l.amount) FILTER (
                    WHERE l.is_tax AND (l.is_origin OR l.is_exigible)), 0)     AS remaining_tax_end
            FROM (
                SELECT
                    am.id                       AS origin_id,
                    am.move_type                AS move_type,
                    am.amount_total             AS document_total,
                    src.id = am.id              AS is_origin,
                    src.date < %(date_from)s    AS is_prior,
                    aml.tax_line_id IS NOT NULL AS is_tax,
                    CASE WHEN src.id = am.id THEN 1 ELSE -1 END
                        * %(sign)s * aml.balance AS amount,
                    %(has_tax_grid_tag)s        AS is_exigible
                FROM account_move am
                JOIN account_move src
                  ON src.id = am.id
                  OR (    src.tax_cash_basis_origin_move_id = am.id
                      AND src.state = 'posted'
                      AND src.date <= %(date_to)s)
                JOIN account_move_line aml ON aml.move_id = src.id
                WHERE am.id IN %(origin_ids)s
                  AND (
                      aml.tax_line_id IS NOT NULL
                      OR EXISTS (
                          SELECT 1
                            FROM account_move_line_account_tax_rel r
                           WHERE r.account_move_line_id = aml.id
                      )
                  )
            ) l
            GROUP BY l.origin_id, l.move_type, l.document_total
            """,
            origin_ids=tuple(origin_ids),
            date_from=date_from,
            date_to=date_to,
            sign=-1 if tax_type_use == "sale" else 1,
            has_tax_grid_tag=self._tax_grid_tag_sql("aml"),
        ))

        result = {}
        for row in self.env.cr.dictfetchall():
            document_total = row["document_total"] or 0.0
            if row["move_type"] in ("in_refund", "out_refund"):
                document_total = -document_total
            result[row["origin_id"]] = {
                "document_total": document_total,
                "remaining_base_start": row["remaining_base_start"],
                "remaining_base_end": row["remaining_base_end"],
                "remaining_tax_start": row["remaining_tax_start"],
                "remaining_tax_end": row["remaining_tax_end"],
            }
        return result

    def _get_caba_origin_candidates_domain(self, options, tax_type_use):
        """Domain narrowing the origins that still carry non-exigible tax at Date To."""
        return [
            ("account_id.account_type", "in", ("asset_receivable", "liability_payable")),
            ("open_on", "<=", options["date"]["date_to"]),
            ("residual_at_date", "!=", 0),
            ("move_id.tax_cash_basis_origin_move_id", "=", False),
            "|",
            ("move_id.line_ids.tax_line_id.tax_exigibility", "=", "on_payment"),
            ("move_id.line_ids.tax_ids.tax_exigibility", "=", "on_payment"),
            "|",
            ("move_id.line_ids.tax_line_id.type_tax_use", "=", tax_type_use),
            ("move_id.line_ids.tax_ids.type_tax_use", "=", tax_type_use),
        ]

    def _query_open_caba_origins(self, report, options, tax_type_use):
        """Find the on_payment invoices not yet settled at Date To."""
        query = report._get_report_query(
            options, "from_beginning",
            domain=self._get_caba_origin_candidates_domain(options, tax_type_use),
        )
        lang = self.env.user.lang or get_lang(self.env).code
        account_journal_name = self.with_context(lang=lang).env["account.journal"]._field_to_sql("aj", "name")

        self.env.cr.execute(SQL(
            """
            SELECT DISTINCT
                   am.id, am.name, am.date, am.move_type,
                   %(account_journal_name)s AS journal_name,
                   rp.name AS partner_name, rp.vat AS partner_vat
              FROM %(table_references)s
              JOIN account_move am     ON am.id = account_move_line.move_id
              JOIN account_journal aj  ON aj.id = am.journal_id
         LEFT JOIN res_partner rp      ON rp.id = am.partner_id
             WHERE %(search_condition)s
          ORDER BY am.date, am.id
            """,
            table_references=query.from_clause,
            search_condition=query.where_clause,
            account_journal_name=account_journal_name,
        ))
        return self.env.cr.dictfetchall()

    def _query_reverse_charge_moves(self, options):
        """Fetch purchase moves that contain reverse-charge tax lines.

        Reverse-charge taxes are identified by having at least one repartition
        line with a negative factor_percent.
        """
        reverse_charge_tax_ids = set(options.get("reverse_charge_tax_ids") or [])
        if not reverse_charge_tax_ids:
            return []

        date_from = options["date"]["date_from"]
        date_to = options["date"]["date_to"]
        lang = self.env.user.lang or get_lang(self.env).code
        account_journal_name = self.with_context(lang=lang).env["account.journal"]._field_to_sql("aj", "name")

        self.env.cr.execute(SQL(
            """
            SELECT
                am.id                AS move_id,
                am.name              AS move_name,
                am.date              AS date,
                am.move_type         AS move_type,
                %(account_journal_name)s AS journal_name,
                rp.name              AS partner_name,
                rp.vat               AS partner_vat,
                (CASE WHEN am.move_type IN ('out_invoice', 'out_refund') THEN -1 ELSE 1 END)
                    * (SELECT COALESCE(SUM(bl.balance), 0)
                         FROM account_move_line bl
                        WHERE bl.move_id = am.id
                          AND bl.tax_line_id IS NULL
                          AND EXISTS (
                              SELECT 1
                                FROM account_move_line_account_tax_rel br
                               WHERE br.account_move_line_id = bl.id
                          )) AS base_amount
            FROM account_move am
            JOIN account_journal aj  ON aj.id = am.journal_id
            LEFT JOIN res_partner rp ON rp.id = am.partner_id
            WHERE am.company_id = %(company_id)s
              AND am.state      = 'posted'
              AND am.date      >= %(date_from)s
              AND am.date      <= %(date_to)s
              AND aj.type       = 'purchase'
              AND EXISTS (
                  SELECT 1 FROM account_move_line sub
                   WHERE sub.move_id = am.id
                     AND sub.tax_line_id IN %(reverse_charge_tax_ids)s
              )
            ORDER BY am.date, am.id
            """,
            account_journal_name=account_journal_name,
            company_id=self.env.company.id,
            date_from=date_from,
            date_to=date_to,
            reverse_charge_tax_ids=tuple(reverse_charge_tax_ids),
        ))
        return self.env.cr.dictfetchall()

    def _query_tax_breakdown_by_move(self, move_ids, tax_type_use):
        """Build a per-move, per-tax breakdown of base and tax amounts.

        For each move, groups journal items by tax_id and classifies them as:
        - 'base': lines linked to a tax via the many2many (not tax lines).
        - 'tax_positive': tax lines of a repartition line with a positive factor.
        - 'tax_negative': tax lines of a repartition line with a negative

        Returns nested dict: {move_id: {(tax_id, line_type): amount}}.
        """
        if not move_ids:
            return {}

        self.env.cr.execute(SQL(
            """
            SELECT
                aml.move_id                                   AS move_id,
                COALESCE(aml.tax_line_id, tr.account_tax_id)  AS tax_id,
                aml.tax_line_id IS NOT NULL                   AS is_tax_line,
                COALESCE(rep.factor_percent, 0) < 0           AS is_negative_factor,
                %(sign)s * SUM(aml.balance)                   AS amount
            FROM account_move_line aml
            LEFT JOIN account_tax_repartition_line rep
                ON rep.id = aml.tax_repartition_line_id
            LEFT JOIN account_move_line_account_tax_rel tr
                ON tr.account_move_line_id = aml.id
               AND aml.tax_line_id IS NULL
            WHERE aml.move_id IN %(move_ids)s
              AND (
                  (aml.tax_line_id IS NULL)
                  OR
                  (aml.tax_line_id IS NOT NULL AND %(has_tax_grid_tag)s)
              )
            GROUP BY aml.move_id, aml.tax_line_id, tr.account_tax_id,
                     aml.tax_line_id IS NOT NULL, COALESCE(rep.factor_percent, 0) < 0
            """,
            move_ids=tuple(move_ids),
            sign=-1 if tax_type_use == "sale" else 1,
            has_tax_grid_tag=self._tax_grid_tag_sql("aml"),
        ))

        breakdown = {}
        for row in self.env.cr.dictfetchall():
            if not row["tax_id"]:
                continue
            move_bd = breakdown.setdefault(row["move_id"], {})
            if not row["is_tax_line"]:
                line_type = "base"
            elif row["is_negative_factor"]:
                line_type = "tax_negative"
            else:
                line_type = "tax_positive"
            key = (row["tax_id"], line_type)
            move_bd[key] = move_bd.get(key, 0.0) + row["amount"]
        return breakdown

    def _format_move_row(self, raw_row, tax_breakdown, extra=None):
        row = {
            "move_id": raw_row["move_id"],
            "move_name": raw_row["move_name"],
            "date": raw_row["date"],
            "origin_id": raw_row["move_id"],
            "caba_date": raw_row.get("caba_date") or raw_row["date"],
            "move_type": raw_row["move_type"],
            "journal_name": raw_row["journal_name"] or "",
            "partner_name": raw_row["partner_name"] or "",
            "partner_vat": raw_row["partner_vat"] or "",
            "is_caba": False,
            "is_reverse_charge": False,
            "tax_amount": raw_row.get("tax_amount") or 0.0,
            "base_amount": raw_row.get("base_amount") or 0.0,
            "document_total": (raw_row.get("tax_amount") or 0.0) + (raw_row.get("base_amount") or 0.0),
            "tag_breakdown": tax_breakdown,
        }
        if extra:
            row.update(extra)
        return row

    def _adjust_reverse_charge_tax_amounts(self, rows, options):
        """Recover the deductible tax of self assessed purchases.

        Reverse charge and intra-community taxes book a mirrored pair of tax
        lines, both carrying a tax grid tag, so they cancel each other out in
        the tax_amount aggregation. The deductible leg is added back here and
        the row flagged, so the XLSX export can handle it correctly.
        """
        reverse_charge_tax_ids = set(options.get("reverse_charge_tax_ids") or [])
        if not reverse_charge_tax_ids:
            return
        for row in rows:
            breakdown = row.get("tag_breakdown", {})
            for (tax_id, line_type), amount in breakdown.items():
                if tax_id in reverse_charge_tax_ids and line_type == "tax_positive":
                    row["tax_amount"] += amount
                    row["is_reverse_charge"] = True
            if row["is_reverse_charge"]:
                row["document_total"] = row["base_amount"]

    def _get_reverse_charge_tax_ids(self):
        """Return the IDs of reverse-charge purchase taxes."""
        return list(self.env["account.tax"].search([
            ("type_tax_use", "=", "purchase"),
            ("repartition_line_ids.repartition_type", "=", "tax"),
            ("repartition_line_ids.document_type", "=", "invoice"),
            ("repartition_line_ids.factor_percent", "<", 0),
        ]).ids)

    def _get_tax_column_specs(self, rows):
        """Build the list of dynamic tax column specifications for the XLSX export."""
        all_tax_ids = {tax_id for row in rows for tax_id, _ in row.get("tag_breakdown", {})}

        if not all_tax_ids:
            return []

        taxes = self.env["account.tax"].browse(list(all_tax_ids)).sorted(key=lambda t: (t.sequence, t.id))

        specs = []
        for tax in taxes:
            invoice_lines = tax.repartition_line_ids.filtered(lambda line: line.document_type == "invoice")
            specs.append({
                "tax_id": tax.id,
                "label": tax._get_description_plaintext() or tax.name,
                "has_base": any(line.repartition_type == "base" for line in invoice_lines),
                "has_tax": any(line.repartition_type == "tax" and line.factor_percent >= 0 for line in invoice_lines),
            })

        return specs

    # -------------------------------------------------------------------------
    # XLSX export
    # -------------------------------------------------------------------------

    def ro_export_to_xlsx(self, options):
        report = self.env["account.report"].browse(options["report_id"])
        tax_type_use = "sale" if report == self.env.ref("l10n_ro_reports_sale_purchase.l10n_ro_sale_tax_report") else "purchase"
        all_rows = self._collect_all_rows(report, options, tax_type_use)
        all_rows.sort(key=lambda row: row.get("date") or "")
        return self._build_xlsx(options, all_rows, tax_type_use)

    def _build_xlsx(self, options, rows, tax_type_use):
        is_sale = tax_type_use == "sale"
        report_type = "Vanzari" if is_sale else "Cumparari"
        entity_label = "Client" if is_sale else "Furnizor"
        payment_label = "Incasare" if is_sale else "Plata"
        reverse_charge_tax_ids = set(options.get("reverse_charge_tax_ids") or [])

        specs = self._get_tax_column_specs(rows)
        col_idx = 9
        for spec in specs:
            spec["base_col"] = col_idx
            col_idx += 1
            if spec["has_tax"]:
                spec["tax_col"] = col_idx
                col_idx += 1
            else:
                spec["tax_col"] = None

        has_caba = any(row.get("is_caba") for row in rows)
        caba_cols = {}
        if has_caba:
            caba_cols = {
                "payment_amount": col_idx,
                "exig_base": col_idx + 1,
                "exig_tax": col_idx + 2,
                "neexig_base": col_idx + 3,
                "neexig_tax": col_idx + 4,
            }
        last_col = (
            max(caba_cols.values()) if caba_cols
            else (specs[-1]["tax_col"] or specs[-1]["base_col"]) if specs
            else 8
        )

        output = io.BytesIO()
        workbook = xlsxwriter.Workbook(output, {"in_memory": True})
        sheet = workbook.add_worksheet(f"Jurnal {report_type}")

        fmt = {
            "title": workbook.add_format({"bold": True, "font_size": 14, "align": "center", "valign": "vcenter"}),
            "date_label": workbook.add_format({"bold": True, "align": "right", "valign": "vcenter"}),
            "date_cell": workbook.add_format({"num_format": "dd-mmm-yy", "align": "left", "valign": "vcenter"}),
            "header": workbook.add_format({"bold": True, "bg_color": "#808080", "border": 1, "align": "center", "text_wrap": True}),
            "number": workbook.add_format({"num_format": "#,##0.00", "border": 1}),
            "integer": workbook.add_format({"num_format": "0", "border": 1, "align": "center"}),
            "date": workbook.add_format({"num_format": "dd/mm/yyyy", "border": 1, "align": "center"}),
            "text": workbook.add_format({"border": 1, "align": "center"}),
        }

        def write_num(r, c, value):
            if value:
                sheet.write(r, c, value, fmt["number"])
            else:
                sheet.write_blank(r, c, None, fmt["number"])

        sheet.merge_range(0, 0, 0, last_col, f"Jurnal pentru {report_type} – {self.env.company.name}", fmt["title"])
        sheet.set_row(0, 20)
        date_from = datetime.strptime(options["date"]["date_from"], "%Y-%m-%d")
        date_to = datetime.strptime(options["date"]["date_to"], "%Y-%m-%d")
        sheet.write(1, 2, "De la data:", fmt["date_label"])
        sheet.write(1, 3, date_from, fmt["date_cell"])
        sheet.write(2, 2, "Pana la data:", fmt["date_label"])
        sheet.write(2, 3, date_to, fmt["date_cell"])

        fixed_headers = [
            "Nr. Crt", "Sursa Document", "Numar Document", "Data Document",
            f"Nume {entity_label}", f"CUI {entity_label}",
            f"Numar {payment_label}", f"Data {payment_label}",
            "Total Document (inclusiv TVA)",
        ]
        for c, h in enumerate(fixed_headers):
            sheet.merge_range(5, c, 6, c, h, fmt["header"])
            sheet.set_column(c, c, 15)

        for spec in specs:
            bc = spec["base_col"]
            tc = spec.get("tax_col")
            if tc is not None:
                sheet.merge_range(5, bc, 5, tc, spec["label"], fmt["header"])
                sheet.write(6, bc, "Baza", fmt["header"])
                sheet.write(6, tc, "TVA", fmt["header"])
                sheet.set_column(bc, tc, 13)
            else:
                sheet.merge_range(5, bc, 6, bc, spec["label"], fmt["header"])
                sheet.set_column(bc, bc, 13)

        if caba_cols:
            pa = caba_cols["payment_amount"]
            sheet.merge_range(5, pa, 6, pa, f"Valoare {payment_label}", fmt["header"])
            sheet.set_column(pa, pa, 12)
            sheet.merge_range(5, caba_cols["exig_base"], 5, caba_cols["exig_tax"],
                              "Operatiuni Exigibile", fmt["header"])
            sheet.write(6, caba_cols["exig_base"], "Baza", fmt["header"])
            sheet.write(6, caba_cols["exig_tax"], "TVA", fmt["header"])
            sheet.set_column(caba_cols["exig_base"], caba_cols["exig_tax"], 12)
            sheet.merge_range(5, caba_cols["neexig_base"], 5, caba_cols["neexig_tax"],
                              "Operatiuni Neexigibile", fmt["header"])
            sheet.write(6, caba_cols["neexig_base"], "Baza", fmt["header"])
            sheet.write(6, caba_cols["neexig_tax"], "TVA", fmt["header"])
            sheet.set_column(caba_cols["neexig_base"], caba_cols["neexig_tax"], 12)

        for row_idx, row in enumerate(rows, start=7):
            breakdown = row.get("tag_breakdown", {})

            sheet.write(row_idx, 0, row_idx - 6, fmt["integer"])
            sheet.write(row_idx, 1, row["journal_name"], fmt["text"])
            sheet.write(row_idx, 2, row["move_name"], fmt["text"])
            sheet.write(row_idx, 3, row["date"], fmt["date"])
            sheet.write(row_idx, 4, row["partner_name"], fmt["text"])
            sheet.write(row_idx, 5, row["partner_vat"], fmt["text"])
            sheet.write(row_idx, 6, row.get("payment_name", ""), fmt["text"])
            payment_date = row.get("payment_date")
            sheet.write(row_idx, 7, payment_date, fmt["date"] if payment_date else fmt["text"])
            write_num(row_idx, 8, row["document_total"])

            for spec in specs:
                write_num(row_idx, spec["base_col"], breakdown.get((spec["tax_id"], "base"), 0.0))
                if spec.get("tax_col") is not None:
                    if spec["tax_id"] in reverse_charge_tax_ids:
                        tax_val = breakdown.get((spec["tax_id"], "tax_positive"), 0.0)
                    else:
                        tax_val = sum(
                            v for (tid, t), v in breakdown.items()
                            if tid == spec["tax_id"] and t in ("tax_positive", "tax_negative")
                        )
                    write_num(row_idx, spec["tax_col"], tax_val)

            if caba_cols:
                if row.get("is_caba"):
                    write_num(row_idx, caba_cols["payment_amount"],
                             row.get("exig_base", 0.0) + row.get("exig_tax", 0.0))
                    write_num(row_idx, caba_cols["exig_base"], row.get("exig_base", 0.0))
                    write_num(row_idx, caba_cols["exig_tax"], row.get("exig_tax", 0.0))
                    write_num(row_idx, caba_cols["neexig_base"], row.get("neexig_base", 0.0))
                    write_num(row_idx, caba_cols["neexig_tax"], row.get("neexig_tax", 0.0))
                else:
                    for c in caba_cols.values():
                        sheet.write_blank(row_idx, c, None, fmt["number"])

        if rows:
            total_row = 7 + len(rows)
            first_data = 8
            sheet.write(total_row, 7, "Total", fmt["header"])
            for c in range(8, last_col + 1):
                col_letter = xlsxwriter.utility.xl_col_to_name(c)
                formula = f"=SUM({col_letter}{first_data}:{col_letter}{total_row})"
                sheet.write_formula(total_row, c, formula, fmt["number"])

        workbook.close()
        output.seek(0)
        return {
            "file_name": f"Jurnal_{report_type}_{options['date']['date_to']}.xlsx",
            "file_content": output.read(),
            "file_type": "xlsx",
        }

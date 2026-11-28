import datetime

from odoo.addons.account_reports.tests.common import TestAccountReportsCommon
from odoo.tests import tagged


@tagged("post_install_l10n", "post_install", "-at_install")
class TestL10nRoTaxReport(TestAccountReportsCommon):
    @classmethod
    @TestAccountReportsCommon.setup_country("ro")
    def setUpClass(cls):
        super().setUpClass()
        cls.sale_report = cls.env.ref("l10n_ro_reports_sale_purchase.l10n_ro_sale_tax_report")
        cls.purchase_report = cls.env.ref("l10n_ro_reports_sale_purchase.l10n_ro_purchase_tax_report")

        cls.company = cls.company_data["company"]
        cls.partner_ro = cls.env["res.partner"].create({
            "name": "Romanian Partner",
            "country_id": cls.env.ref("base.ro").id,
        })

        ct = cls.env["account.chart.template"].with_company(cls.company)

        # Sale taxes
        cls.tax_21_sale = ct.ref("tvac_21")
        cls.tax_11_sale = ct.ref("tvac_11")
        cls.tax_21_sale_caba = ct.ref("tvaic_21")

        # Purchase taxes
        cls.tax_21_purchase = ct.ref("tvad_21")
        cls.tax_11_purchase = ct.ref("tvad_11")
        cls.tax_21_purchase_caba = ct.ref("tvaid_21")
        cls.tax_11_purchase_caba = ct.ref("tvaid_11")
        cls.tax_21_purchase_rc = ct.ref("tvatip21")
        cls.tax_nd_50 = ct.ref("tva_ned_21_50")

        # EU intra-community (purchase-side, appears in both reports)
        cls.tax_21_eu_goods = ct.ref("tvati_intrap21b")
        cls.tax_21_eu_services = ct.ref("tvati_intrap21b")

    @staticmethod
    def _dt(date_str):
        """Convert 'YYYY-MM-DD' to datetime for xlsx comparison."""
        return datetime.datetime.strptime(date_str, "%Y-%m-%d")

    # =========================================================================
    # SALE — REPORT LINES
    # =========================================================================

    def test_sale_basic_taxes_and_filtering(self):
        """Regular invoices + credit note; March and draft excluded."""
        inv1 = self._create_invoice_one_line(move_type="out_invoice", price_unit=1000, tax_ids=self.tax_21_sale, partner_id=self.partner_ro, date="2024-04-01", post=True)
        inv2 = self._create_invoice_one_line(move_type="out_invoice", price_unit=500, tax_ids=self.tax_11_sale, partner_id=self.partner_ro, date="2024-04-01", post=True)
        inv3 = self._create_invoice_one_line(move_type="out_refund", price_unit=200, tax_ids=self.tax_21_sale, partner_id=self.partner_ro, date="2024-04-01", post=True)
        self._create_invoice_one_line(move_type="out_invoice", price_unit=999, tax_ids=self.tax_21_sale, partner_id=self.partner_ro, date="2024-03-15", post=True)
        self._create_invoice_one_line(move_type="out_invoice", price_unit=888, tax_ids=self.tax_21_sale, partner_id=self.partner_ro, date="2024-04-01", post=False)

        options = self._generate_options(self.sale_report, "2024-04-01", "2024-04-30", default_options={"unfold_all": True})
        self.assertLinesValues(
            self.sale_report._get_lines(options),
            #   Name                    Vat Total   Invoice total
            [   0,                      5,          6],
            [
                ("Sale Tax Journal",        223.0,      1300.0),
                (inv3.name,                 -42.0,      -200.0),
                (inv2.name,                  55.0,       500.0),
                (inv1.name,                 210.0,      1000.0),
            ],
            options,
        )

    def test_sale_multi_tax_invoice(self):
        """Two tax lines on one invoice → one row, summed."""
        inv = self._create_invoice(
            move_type="out_invoice",
            partner_id=self.partner_ro,
            date="2024-04-01",
            post=True,
            invoice_line_ids=[
                self._prepare_invoice_line(price_unit=1000, tax_ids=self.tax_21_sale),
                self._prepare_invoice_line(price_unit=500, tax_ids=self.tax_11_sale),
            ],
        )
        options = self._generate_options(self.sale_report, "2024-04-01", "2024-04-30", default_options={"unfold_all": True})
        self.assertLinesValues(
            self.sale_report._get_lines(options),
            #   Name                    Vat Total   Invoice total
            [   0,                      5,          6],
            [
                ("Sale Tax Journal",        265.0,      1500.0),
                (inv.name,                  265.0,      1500.0),
            ],
            options,
        )

    def test_sale_caba_unpaid_zeros(self):
        """Unpaid CABA shows zeros; regular shows real amounts."""
        inv1 = self._create_invoice_one_line(move_type="out_invoice", price_unit=1000, tax_ids=self.tax_21_sale, partner_id=self.partner_ro, date="2024-04-01", post=True)
        inv2 = self._create_invoice_one_line(move_type="out_invoice", price_unit=800, tax_ids=self.tax_21_sale_caba, partner_id=self.partner_ro, date="2024-04-01", post=True)

        options = self._generate_options(self.sale_report, "2024-04-01", "2024-04-30", default_options={"unfold_all": True})
        self.assertLinesValues(
            self.sale_report._get_lines(options),
            #   Name                    Vat Total   Invoice total
            [   0,                      5,          6],
            [
                ("Sale Tax Journal",        210.0,      1000.0),
                (inv2.name,                   0.0,         0.0),
                (inv1.name,                 210.0,      1000.0),
            ],
            options,
        )

    def test_sale_caba_paid_replaces_original(self):
        """CABA fully paid same period → payment row, no zero original."""
        inv = self._create_invoice_one_line(move_type="out_invoice", price_unit=1000, tax_ids=self.tax_21_sale_caba, partner_id=self.partner_ro, date="2024-04-01", post=True)
        self._register_payment(inv, amount=inv.amount_total, payment_date="2024-04-15")

        options = self._generate_options(self.sale_report, "2024-04-01", "2024-04-30", default_options={"unfold_all": True})
        caba_line_name = f"{inv.tax_cash_basis_created_move_ids[0].name} ({inv.name})"
        self.assertLinesValues(
            self.sale_report._get_lines(options),
            #   Name                    Vat Total   Invoice total
            [   0,                      5,          6],
            [
                ("Sale Tax Journal",        210.0,      1000.0),
                (caba_line_name,            210.0,      1000.0),
            ],
            options,
        )

    def test_sale_caba_cross_period(self):
        """March CABA, half paid March, half paid April → only April payment."""
        inv = self._create_invoice_one_line(move_type="out_invoice", price_unit=1000, tax_ids=self.tax_21_sale_caba, partner_id=self.partner_ro, date="2024-03-01", post=True)
        half = inv.amount_total / 2
        self._register_payment(inv, amount=half, payment_date="2024-03-15")
        self._register_payment(inv, amount=half, payment_date="2024-04-15")

        options = self._generate_options(self.sale_report, "2024-04-01", "2024-04-30", default_options={"unfold_all": True})
        caba_line_name = f"{inv.tax_cash_basis_created_move_ids[1].name} ({inv.name})"
        self.assertLinesValues(
            self.sale_report._get_lines(options),
            #   Name                    Vat Total   Invoice total
            [   0,                      5,          6],
            [
                ("Sale Tax Journal",        105.0,       500.0),
                (caba_line_name,            105.0,       500.0),
            ],
            options,
        )

    def test_sale_caba_carryforward(self):
        """Unpaid March CABA carries forward with zeros;
        fully-paid March CABA excluded.
        """
        unpaid = self._create_invoice_one_line(move_type="out_invoice", price_unit=500, tax_ids=self.tax_21_sale_caba, partner_id=self.partner_ro, date="2024-03-01", post=True)
        paid = self._create_invoice_one_line(move_type="out_invoice", price_unit=700, tax_ids=self.tax_21_sale_caba, partner_id=self.partner_ro, date="2024-03-10", post=True)
        self._register_payment(paid, amount=paid.amount_total, payment_date="2024-03-20")

        options = self._generate_options(self.sale_report, "2024-04-01", "2024-04-30", default_options={"unfold_all": True})
        self.assertLinesValues(
            self.sale_report._get_lines(options),
            #   Name                    Vat Total   Invoice total
            [   0,                      5,          6],
            [
                ("Sale Tax Journal",          0.0,         0.0),
                (unpaid.name,                 0.0,         0.0),
            ],
            options,
        )

    def test_sale_caba_closed_period_unaffected_by_later_full_payment(self):
        """An unpaid CABA invoice keeps its row, and its non-exigible amounts,
        in the period it was still unpaid in once a later period pays it.

        The report of a closed period has to be a function of what was posted
        up to Date To. Selecting origins on amount_residual made it a function
        of the state they happen to be in now, so an April invoice dropped out
        of the April journal the moment May settled it in full.
        """
        inv = self._create_invoice_one_line(move_type="out_invoice", price_unit=600, tax_ids=self.tax_21_sale_caba, partner_id=self.partner_ro, date="2024-04-01", post=True)
        options = self._generate_options(self.sale_report, "2024-04-01", "2024-04-30", default_options={"unfold_all": True})

        def assert_april_journal():
            self.assertLinesValues(
                self.sale_report._get_lines(options),
                #   Name                    Vat Total   Invoice total
                [   0,                      5,          6],
                [
                    ("Sale Tax Journal",        0.0,         0.0),
                    (inv.name,                  0.0,         0.0),
                ],
                options,
            )
            rows = self.env["l10n_ro.tax.report.handler"]._collect_all_rows(self.sale_report, options, "sale")
            caba_row = next(row for row in rows if row["is_caba"])
            self.assertEqual(caba_row["neexig_base"], 600.0)
            self.assertEqual(caba_row["neexig_tax"], 126.0)

        assert_april_journal()

        self._register_payment(inv, amount=inv.amount_total, payment_date="2024-05-15")
        self.env.flush_all()

        assert_april_journal()

    def test_sale_caba_settles_when_payments_round_base_and_tax_apart(self):
        """An origin is settled on its residual, not on what the subtraction landed on.

        Each cash basis entry rounds its base and its tax on its own, and the
        last one takes the whole tax remainder: 826.45 + 347.11 + 826.45 adds up
        to 2000.01 of base against the 2000 of the invoice. Subtracting that
        from the invoice leaves -0.01 of non-exigible base, which is too much to
        pass for zero at two decimals, so the invoice would report a cent it
        does not owe and never leave the journal.
        """
        handler = self.env["l10n_ro.tax.report.handler"]
        inv = self._create_invoice_one_line(move_type="out_invoice", price_unit=2000, tax_ids=self.tax_21_sale_caba, partner_id=self.partner_ro, date="2024-03-01", post=True)
        self._register_payment(inv, amount=1000, payment_date="2024-04-09")
        self._register_payment(inv, amount=420, payment_date="2024-05-08")
        self._register_payment(inv, amount=1000, payment_date="2024-06-04")
        self.env.flush_all()

        june = self._generate_options(self.sale_report, "2024-06-01", "2024-06-30", default_options={"unfold_all": True})
        final_payment = next(row for row in handler._collect_all_rows(self.sale_report, june, "sale") if row["origin_id"] == inv.id)
        self.assertEqual(final_payment["neexig_base"], 0.0)
        self.assertEqual(final_payment["neexig_tax"], 0.0)

        july = self._generate_options(self.sale_report, "2024-07-01", "2024-07-31", default_options={"unfold_all": True})
        self.assertFalse([row for row in handler._collect_all_rows(self.sale_report, july, "sale") if row["origin_id"] == inv.id])

    def test_sale_eu_intra_community_bill(self):
        """EU goods/services bills appear in sale report with tax amounts."""
        bill1 = self._create_invoice_one_line(move_type="in_invoice", price_unit=1600, tax_ids=self.tax_21_eu_goods, partner_id=self.partner_ro, date="2024-04-01", post=True)
        bill2 = self._create_invoice_one_line(move_type="in_invoice", price_unit=2600, tax_ids=self.tax_21_eu_services, partner_id=self.partner_ro, date="2024-04-01", post=True)

        options = self._generate_options(self.sale_report, "2024-04-01", "2024-04-30", default_options={"unfold_all": True})
        self.assertLinesValues(
            self.sale_report._get_lines(options),
            #   Name                    Vat Total   Invoice total
            [   0,                      5,          6],
            [
                ("Sale Tax Journal",        882.0,      4200.0),
                (bill2.name,                546.0,      2600.0),
                (bill1.name,                336.0,      1600.0),
            ],
            options,
        )

    def test_sale_rc_bill_injected(self):
        """RC bill appears in sale report alongside regular invoices."""
        bill1 = self._create_invoice_one_line(move_type="in_invoice", price_unit=500, tax_ids=self.tax_21_purchase_rc, partner_id=self.partner_ro, date="2024-04-01", post=True)
        inv1 = self._create_invoice_one_line(move_type="out_invoice", price_unit=1000, tax_ids=self.tax_21_sale, partner_id=self.partner_ro, date="2024-04-01", post=True)

        options = self._generate_options(self.sale_report, "2024-04-01", "2024-04-30", default_options={"unfold_all": True})
        self.assertLinesValues(
            self.sale_report._get_lines(options),
            #   Name                    Vat Total   Invoice total
            [   0,                      5,          6],
            [
                ("Sale Tax Journal",        315.0,      1500.0),
                (inv1.name,                 210.0,      1000.0),
                (bill1.name,                105.0,       500.0),
            ],
            options,
        )

    def test_sale_misc_entry_signs(self):
        """A misc sale entry is reported positive, its reversal negative."""
        entry = self._create_invoice(
            move_type="entry", date="2024-04-01", post=True,
            invoice_line_ids=[
                self._prepare_invoice_line(price_unit=100, balance=-100.0, tax_ids=self.tax_11_sale, account_id=self.company_data["default_account_revenue"]),
            ],
        )
        reversal = self._reverse_invoice(entry, date="2024-04-01")
        self.env.flush_all()

        options = self._generate_options(self.sale_report, "2024-04-01", "2024-04-30")
        rows = self.env["l10n_ro.tax.report.handler"]._collect_all_rows(self.sale_report, options, "sale")
        self.assertEqual({row["move_id"]: row["document_total"] for row in rows}, {entry.id: 111.0, reversal.id: -111.0})

    def test_sale_caba_negative_line_lowers_non_exigible(self):
        """A negative line (e.g. a deducted down payment) lowers the non-exigible base."""
        self._create_invoice(
            move_type="out_invoice", partner_id=self.partner_ro, date="2024-04-01", post=True,
            invoice_line_ids=[
                self._prepare_invoice_line(price_unit=1000, tax_ids=self.tax_21_sale_caba),
                self._prepare_invoice_line(price_unit=-300, tax_ids=self.tax_21_sale_caba),
            ],
        )

        options = self._generate_options(self.sale_report, "2024-04-01", "2024-04-30")
        [row] = self.env["l10n_ro.tax.report.handler"]._collect_all_rows(self.sale_report, options, "sale")
        self.assertEqual((row["neexig_base"], row["neexig_tax"]), (700.0, 147.0))

    def test_purchase_basic_taxes(self):
        """Two bills (different taxes) + credit note."""
        inv1 = self._create_invoice_one_line(move_type="in_invoice", price_unit=800, tax_ids=self.tax_21_purchase, partner_id=self.partner_ro, date="2024-04-01", post=True)
        inv2 = self._create_invoice_one_line(move_type="in_invoice", price_unit=300, tax_ids=self.tax_11_purchase, partner_id=self.partner_ro, date="2024-04-01", post=True)
        inv3 = self._create_invoice_one_line(move_type="in_refund", price_unit=100, tax_ids=self.tax_21_purchase, partner_id=self.partner_ro, date="2024-04-01", post=True)

        options = self._generate_options(self.purchase_report, "2024-04-01", "2024-04-30", default_options={"unfold_all": True})
        self.assertLinesValues(
            self.purchase_report._get_lines(options),
            #   Name                        Vat Total   Invoice total
            [   0,                          5,          6],
            [
                ("Purchase Tax Journal",        180.0,      1000.0),
                (inv3.name,                     -21.0,      -100.0),
                (inv2.name,                      33.0,       300.0),
                (inv1.name,                     168.0,       800.0),
            ],
            options,
        )

    def test_purchase_rc_shows_tax(self):
        """RC bill shows deductible tax, not zero."""
        inv = self._create_invoice_one_line(move_type="in_invoice", price_unit=500, tax_ids=self.tax_21_purchase_rc, partner_id=self.partner_ro, date="2024-04-01", post=True)

        options = self._generate_options(self.purchase_report, "2024-04-01", "2024-04-30", default_options={"unfold_all": True})
        self.assertLinesValues(
            self.purchase_report._get_lines(options),
            #   Name                        Vat Total   Invoice total
            [   0,                          5,          6],
            [
                ("Purchase Tax Journal",        105.0,       500.0),
                (inv.name,                      105.0,       500.0),
            ],
            options,
        )

    def test_purchase_partial_deductible(self):
        """21% ND 50%: only deductible portion reported."""
        inv = self._create_invoice_one_line(move_type="in_invoice", price_unit=1000, tax_ids=self.tax_nd_50, partner_id=self.partner_ro, date="2024-04-01", post=True)

        options = self._generate_options(self.purchase_report, "2024-04-01", "2024-04-30", default_options={"unfold_all": True})
        self.assertLinesValues(
            self.purchase_report._get_lines(options),
            #   Name                        Vat Total   Invoice total
            [   0,                          5,          6],
            [
                ("Purchase Tax Journal",        105.0,      1000.0),
                (inv.name,                      105.0,      1000.0),
            ],
            options,
        )

    def test_purchase_caba_one_line_two_taxes(self):
        """One line carrying two CABA taxes must not count its base twice.

        The tax breakdown repeats the base of a line under each of its taxes,
        which is what the per-tax columns need. Summing those keys used to
        report the base once per tax in "Operatiuni Exigibile".
        """
        inv = self._create_invoice(
            move_type="in_invoice",
            partner_id=self.partner_ro,
            date="2024-04-01",
            post=True,
            invoice_line_ids=[
                self._prepare_invoice_line(
                    price_unit=300,
                    tax_ids=self.tax_21_purchase_caba + self.tax_11_purchase_caba,
                ),
            ],
        )
        # 300 base + 63 (21%) + 33 (11%)
        self.assertEqual(inv.amount_total, 396.0)
        self._register_payment(inv, amount=inv.amount_total, payment_date="2024-04-10")
        self.env.flush_all()

        options = self._generate_options(self.purchase_report, "2024-04-01", "2024-04-30")
        rows = self.env["l10n_ro.tax.report.handler"]._collect_all_rows(self.purchase_report, options, "purchase")
        caba_row = next(row for row in rows if row["is_caba"])

        self.assertEqual(caba_row["exig_base"], 300.0, "the base must be counted once, not once per tax")
        self.assertEqual(caba_row["exig_tax"], 96.0)
        self.assertEqual(caba_row["neexig_base"], 0.0)
        self.assertEqual(caba_row["neexig_tax"], 0.0)

        # The per-tax breakdown still reports the full base under each tax,
        # so both dynamic "Baza" columns keep showing 300.
        bd = caba_row["tag_breakdown"]
        self.assertEqual(bd[self.tax_21_purchase_caba.id, "base"], 300.0)
        self.assertEqual(bd[self.tax_11_purchase_caba.id, "base"], 300.0)

    def test_purchase_caba_closed_period_unaffected_by_later_full_payment(self):
        """Same as the sale side: a bill still unpaid at the end of April keeps
        its non-exigible amounts there once May pays it in full.
        """
        inv = self._create_invoice_one_line(move_type="in_invoice", price_unit=500, tax_ids=self.tax_21_purchase_caba, partner_id=self.partner_ro, date="2024-04-01", post=True)
        options = self._generate_options(self.purchase_report, "2024-04-01", "2024-04-30", default_options={"unfold_all": True})

        def assert_april_journal():
            self.assertLinesValues(
                self.purchase_report._get_lines(options),
                #   Name                        Vat Total   Invoice total
                [   0,                          5,          6],
                [
                    ("Purchase Tax Journal",        0.0,         0.0),
                    (inv.name,                      0.0,         0.0),
                ],
                options,
            )
            rows = self.env["l10n_ro.tax.report.handler"]._collect_all_rows(self.purchase_report, options, "purchase")
            caba_row = next(row for row in rows if row["is_caba"])
            self.assertEqual(caba_row["neexig_base"], 500.0)
            self.assertEqual(caba_row["neexig_tax"], 105.0)

        assert_april_journal()

        self._register_payment(inv, amount=inv.amount_total, payment_date="2024-05-15")
        self.env.flush_all()

        assert_april_journal()

    def test_purchase_caba_untaxed_line_kept_out_of_tax(self):
        """An untaxed line must not inflate the non-exigible tax.

        The non-exigible amounts used to be a base/tax proportion applied to the
        outstanding balance. The proportion was measured over the taxed lines
        only but applied to amount_total, so an untaxed line leaked into the tax
        column (here it would report 227.36 instead of 210.00).
        """
        inv = self._create_invoice(
            move_type="in_invoice",
            partner_id=self.partner_ro,
            date="2024-04-01",
            post=True,
            invoice_line_ids=[
                self._prepare_invoice_line(price_unit=1000, tax_ids=self.tax_21_purchase_caba),
                self._prepare_invoice_line(price_unit=100, tax_ids=self.env["account.tax"]),
            ],
        )
        # 1000 taxed + 210 tax + 100 untaxed
        self.assertEqual(inv.amount_total, 1310.0)
        self.env.flush_all()

        options = self._generate_options(self.purchase_report, "2024-04-01", "2024-04-30")
        rows = self.env["l10n_ro.tax.report.handler"]._collect_all_rows(self.purchase_report, options, "purchase")
        caba_row = next(row for row in rows if row["is_caba"])

        self.assertEqual(caba_row["neexig_base"], 1000.0)
        self.assertEqual(caba_row["neexig_tax"], 210.0, "the untaxed line must not be spread over base and tax")

    def test_purchase_document_total_partial_deductible(self):
        """The non-deductible half of the tax stays out of the document total.

        The journal reports what the document brings to the tax return, so the
        total is the taxable base plus the tax actually due on it, matching the
        two figures the report itself displays. The other half of a partially
        deductible tax is booked as an expense and is left out, which makes the
        total differ from the amount the supplier invoiced (1210 here).
        """
        inv = self._create_invoice_one_line(
            move_type="in_invoice", price_unit=1000, tax_ids=self.tax_nd_50,
            partner_id=self.partner_ro, date="2024-04-01", post=True,
        )
        # 1000 base + 105 deductible + 105 non-deductible
        self.assertEqual(inv.amount_total, 1210.0)
        self.env.flush_all()

        options = self._generate_options(self.purchase_report, "2024-04-01", "2024-04-30")
        rows = self.env["l10n_ro.tax.report.handler"]._collect_all_rows(self.purchase_report, options, "purchase")
        row = next(r for r in rows if r["move_id"] == inv.id)

        self.assertEqual(row["tax_amount"], 105.0)
        self.assertEqual(row["base_amount"], 1000.0)
        self.assertEqual(row["document_total"], 1105.0, "the total is what the report displays, base plus due tax")

    def test_purchase_document_total_untaxed_line(self):
        """A line without tax stays out of the document total too.

        It carries no tax at all, so it is neither a taxable base nor tax and
        the query that feeds the report never sees it. Same consequence as the
        test above: the total does not match what the supplier invoiced (1310).
        """
        inv = self._create_invoice(
            move_type="in_invoice", partner_id=self.partner_ro, date="2024-04-01", post=True,
            invoice_line_ids=[
                self._prepare_invoice_line(price_unit=1000, tax_ids=self.tax_21_purchase),
                self._prepare_invoice_line(price_unit=100, tax_ids=self.env["account.tax"]),
            ],
        )
        # 1000 taxed + 210 tax + 100 untaxed
        self.assertEqual(inv.amount_total, 1310.0)
        self.env.flush_all()

        options = self._generate_options(self.purchase_report, "2024-04-01", "2024-04-30")
        rows = self.env["l10n_ro.tax.report.handler"]._collect_all_rows(self.purchase_report, options, "purchase")
        row = next(r for r in rows if r["move_id"] == inv.id)

        self.assertEqual(row["base_amount"], 1000.0, "the untaxed line is not a taxable base")
        self.assertEqual(row["document_total"], 1210.0, "and it does not reach the total either")

    def test_purchase_eu_intra_community(self):
        """EU goods/services appear in purchase report."""
        inv1 = self._create_invoice_one_line(move_type="in_invoice", price_unit=1600, tax_ids=self.tax_21_eu_goods, partner_id=self.partner_ro, date="2024-04-01", post=True)
        inv2 = self._create_invoice_one_line(move_type="in_invoice", price_unit=2600, tax_ids=self.tax_21_eu_services, partner_id=self.partner_ro, date="2024-04-01", post=True)

        options = self._generate_options(self.purchase_report, "2024-04-01", "2024-04-30", default_options={"unfold_all": True})
        self.assertLinesValues(
            self.purchase_report._get_lines(options),
            #   Name                        Vat Total   Invoice total
            [   0,                          5,          6],
            [
                ("Purchase Tax Journal",        882.0,      4200.0),
                (inv2.name,                     546.0,      2600.0),
                (inv1.name,                     336.0,      1600.0),
            ],
            options,
        )

    def test_purchase_scenario_xlsx(self):
        """Full purchase scenario validated via Excel export (12 rows).

        Purchase XLSX columns:
        1: Nr.Crt  2: Journal  3: Doc number  4: Doc date  5: Partner
        7: Payment number  8: Payment date  9: Doc total incl. TVA
        10-11: CABA 11% (Baza / TVA)         12-13: CABA 21% (Baza / TVA)
        14-15: 11% (Baza / TVA)              16-17: 21% (Baza / TVA)
        18-19: EU Intra-Community (Baza / TVA)
        20: Payment amount  21-22: Exigible (Baza / TVA)
        23-24: Neexigible (Baza / TVA)
        """
        partner = self.partner_ro.name
        m = {}

        m["regular"] = self._create_invoice_one_line(move_type="in_invoice", price_unit=1000, tax_ids=self.tax_21_purchase, partner_id=self.partner_ro, date="2024-04-01", post=True)
        m["mixed"] = self._create_invoice(
            move_type="in_invoice",
            partner_id=self.partner_ro,
            date="2024-04-01",
            post=True,
            invoice_line_ids=[
                self._prepare_invoice_line(price_unit=200, tax_ids=self.tax_21_purchase),
                self._prepare_invoice_line(price_unit=600, tax_ids=self.tax_11_purchase),
            ],
        )
        m["eu_g"] = self._create_invoice_one_line(move_type="in_invoice", price_unit=1600, tax_ids=self.tax_21_eu_goods, partner_id=self.partner_ro, date="2024-04-01", post=True)
        m["eu_s"] = self._create_invoice_one_line(move_type="in_invoice", price_unit=2600, tax_ids=self.tax_21_eu_services, partner_id=self.partner_ro, date="2024-04-01", post=True)

        m["caba_paid"] = self._create_invoice_one_line(move_type="in_invoice", price_unit=100, tax_ids=self.tax_21_purchase_caba, partner_id=self.partner_ro, date="2024-04-01", post=True)
        p_caba_paid = self._register_payment(m["caba_paid"], amount=m["caba_paid"].amount_total, payment_date="2024-04-10")

        m["caba_unpaid"] = self._create_invoice_one_line(move_type="in_invoice", price_unit=200, tax_ids=self.tax_21_purchase_caba, partner_id=self.partner_ro, date="2024-04-01", post=True)

        m["caba_mar_unpaid"] = self._create_invoice_one_line(move_type="in_invoice", price_unit=1000, tax_ids=self.tax_11_purchase_caba, partner_id=self.partner_ro, date="2024-03-01", post=True)
        m["caba_mar_partial"] = self._create_invoice_one_line(move_type="in_invoice", price_unit=100, tax_ids=self.tax_21_purchase_caba, partner_id=self.partner_ro, date="2024-03-01", post=True)
        self._register_payment(m["caba_mar_partial"], amount=60.5, payment_date="2024-03-15")

        m["caba_feb"] = self._create_invoice_one_line(move_type="in_invoice", price_unit=2000, tax_ids=self.tax_11_purchase_caba, partner_id=self.partner_ro, date="2024-02-01", post=True)
        self._register_payment(m["caba_feb"], amount=555.0, payment_date="2024-03-15")
        p_caba_feb_apr = self._register_payment(m["caba_feb"], amount=1110.0, payment_date="2024-04-11")

        m["caba_jan_full"] = self._create_invoice_one_line(move_type="in_invoice", price_unit=1000, tax_ids=self.tax_21_purchase_caba, partner_id=self.partner_ro, date="2024-01-01", post=True)
        self._register_payment(m["caba_jan_full"], amount=605.0, payment_date="2024-02-15")
        p_jan_full_apr = self._register_payment(m["caba_jan_full"], amount=605.0, payment_date="2024-04-15")

        m["caba_jan_2pay"] = self._create_invoice_one_line(move_type="in_invoice", price_unit=3000, tax_ids=self.tax_21_purchase_caba, partner_id=self.partner_ro, date="2024-01-01", post=True)
        p_jan_2pay_1 = self._register_payment(m["caba_jan_2pay"], amount=1210.0, payment_date="2024-04-10")
        p_jan_2pay_2 = self._register_payment(m["caba_jan_2pay"], amount=1210.0, payment_date="2024-04-20")
        self.env.flush_all()
        options = self._generate_options(self.purchase_report, "2024-04-01", "2024-04-30")
        file_content = self.purchase_report.dispatch_report_action(options, "ro_export_to_xlsx")["file_content"]

        self._test_xlsx_file(file_content, {
            7: (1, "Purchases", m["caba_jan_full"].name, self._dt("2024-01-01"), partner, "", p_jan_full_apr.name, self._dt("2024-04-15"), 1210, "", "", "", "", 500, 105, "", "", "", "", 605, 500, 105),
            8: (2, "Purchases", m["caba_jan_2pay"].name, self._dt("2024-01-01"), partner, "", p_jan_2pay_1.name, self._dt("2024-04-10"), 3630, "", "", "", "", 1000, 210, "", "", "", "", 1210, 1000, 210, 2000, 420),
            9: (3, "Purchases", m["caba_jan_2pay"].name, self._dt("2024-01-01"), partner, "", p_jan_2pay_2.name, self._dt("2024-04-20"), 3630, "", "", "", "", 1000, 210, "", "", "", "", 1210, 1000, 210, 1000, 210),
            10: (4, "Purchases", m["caba_feb"].name, self._dt("2024-02-01"), partner, "", p_caba_feb_apr.name, self._dt("2024-04-11"), 2220, "", "", "", "", "", "", 1000, 110, "", "", 1110, 1000, 110, 500, 55),
            11: (5, "Purchases", m["caba_mar_unpaid"].name, self._dt("2024-03-01"), partner, "", "", "", 1110, "", "", "", "", "", "", "", "", "", "", "", "", "", 1000, 110),
            12: (6, "Purchases", m["caba_mar_partial"].name, self._dt("2024-03-01"), partner, "", "", "", 121, "", "", "", "", "", "", "", "", "", "", "", "", "", 50, 10.5),
            13: (7, "Purchases", m["regular"].name, self._dt("2024-04-01"), partner, "", "", "", 1210, 1000, 210),
            14: (8, "Purchases", m["mixed"].name, self._dt("2024-04-01"), partner, "", "", "", 908, 200, 42, 600, 66),
            15: (9, "Purchases", m["eu_g"].name, self._dt("2024-04-01"), partner, "", "", "", 1600, "", "", "", "", "", "", "", "", 1600, 336),
            16: (10, "Purchases", m["eu_s"].name, self._dt("2024-04-01"), partner, "", "", "", 2600, "", "", "", "", "", "", "", "", 2600, 546),
            17: (11, "Purchases", m["caba_paid"].name, self._dt("2024-04-01"), partner, "", p_caba_paid.name, self._dt("2024-04-10"), 121, "", "", "", "", 100, 21, "", "", "", "", 121, 100, 21),
            18: (12, "Purchases", m["caba_unpaid"].name, self._dt("2024-04-01"), partner, "", "", "", 242, "", "", "", "", "", "", "", "", "", "", "", "", "", 200, 42),
            19: ("", "", "", "", "", "", "", "Total"),
        })

    def test_sale_scenario_xlsx(self):
        """Full sale scenario validated via Excel export (10 rows).

        Sale XLSX columns:
        1: Nr.Crt  2: Journal  3: Doc number  4: Doc date  5: Partner
        7: Payment number  8: Payment date  9: Doc total incl. TVA
        10-11: Reverse Charge (Baza / TVA)
        12-13: EU Intra-Community (Baza / TVA)
        14-15: CABA 21% (Baza / TVA)
        16-17: 11% (Baza / TVA)
        18-19: 21% (Baza / TVA)
        20: Payment amount  21-22: Exigible (Baza / TVA)
        23-24: Neexigible (Baza / TVA)
        """
        partner = self.partner_ro.name
        m = {}

        m["r21"] = self._create_invoice_one_line(move_type="out_invoice", price_unit=1000, tax_ids=self.tax_21_sale, partner_id=self.partner_ro, date="2024-04-01", post=True)
        m["r11"] = self._create_invoice_one_line(move_type="out_invoice", price_unit=500, tax_ids=self.tax_11_sale, partner_id=self.partner_ro, date="2024-04-01", post=True)
        m["cn"] = self._create_invoice_one_line(move_type="out_refund", price_unit=200, tax_ids=self.tax_21_sale, partner_id=self.partner_ro, date="2024-04-01", post=True)
        m["multi"] = self._create_invoice(
            move_type="out_invoice",
            partner_id=self.partner_ro,
            date="2024-04-01",
            post=True,
            invoice_line_ids=[
                self._prepare_invoice_line(price_unit=1000, tax_ids=self.tax_21_sale),
                self._prepare_invoice_line(price_unit=500, tax_ids=self.tax_11_sale),
            ],
        )

        m["caba_paid"] = self._create_invoice_one_line(move_type="out_invoice", price_unit=800, tax_ids=self.tax_21_sale_caba, partner_id=self.partner_ro, date="2024-04-01", post=True)
        p_caba_paid = self._register_payment(m["caba_paid"], amount=m["caba_paid"].amount_total, payment_date="2024-04-15")

        m["caba_unpaid"] = self._create_invoice_one_line(move_type="out_invoice", price_unit=600, tax_ids=self.tax_21_sale_caba, partner_id=self.partner_ro, date="2024-04-01", post=True)
        m["caba_mar"] = self._create_invoice_one_line(move_type="out_invoice", price_unit=400, tax_ids=self.tax_21_sale_caba, partner_id=self.partner_ro, date="2024-03-01", post=True)

        m["eu_g"] = self._create_invoice_one_line(move_type="in_invoice", price_unit=1600, tax_ids=self.tax_21_eu_goods, partner_id=self.partner_ro, date="2024-04-01", post=True)
        m["eu_s"] = self._create_invoice_one_line(move_type="in_invoice", price_unit=2600, tax_ids=self.tax_21_eu_services, partner_id=self.partner_ro, date="2024-04-01", post=True)
        m["rc"] = self._create_invoice_one_line(move_type="in_invoice", price_unit=500, tax_ids=self.tax_21_purchase_rc, partner_id=self.partner_ro, date="2024-04-01", post=True)

        # Excluded: March regular and draft
        self._create_invoice_one_line(move_type="out_invoice", price_unit=999, tax_ids=self.tax_21_sale, partner_id=self.partner_ro, date="2024-03-15", post=True)
        self._create_invoice_one_line(move_type="out_invoice", price_unit=888, tax_ids=self.tax_21_sale, partner_id=self.partner_ro, date="2024-04-01", post=False)
        options = self._generate_options(self.sale_report, "2024-04-01", "2024-04-30")
        file_content = self.sale_report.dispatch_report_action(options, "ro_export_to_xlsx")["file_content"]

        self._test_xlsx_file(file_content, {
            7: (1, "Sales", m["caba_mar"].name, self._dt("2024-03-01"), partner, "", "", "", 484, "", "", "", "", "", "", "", "", "", "", "", "", "", 400, 84),
            8: (2, "Sales", m["r21"].name, self._dt("2024-04-01"), partner, "", "", "", 1210, 1000, 210),
            9: (3, "Sales", m["r11"].name, self._dt("2024-04-01"), partner, "", "", "", 555, "", "", 500, 55),
            10: (4, "Sales", m["cn"].name, self._dt("2024-04-01"), partner, "", "", "", -242, -200, -42),
            11: (5, "Sales", m["multi"].name, self._dt("2024-04-01"), partner, "", "", "", 1765, 1000, 210, 500, 55),
            12: (6, "Sales", m["caba_paid"].name, self._dt("2024-04-01"), partner, "", p_caba_paid.name, self._dt("2024-04-15"), 968, "", "", "", "", 800, 168, "", "", "", "", 968, 800, 168),
            13: (7, "Sales", m["caba_unpaid"].name, self._dt("2024-04-01"), partner, "", "", "", 726, "", "", "", "", "", "", "", "", "", "", "", "", "", 600, 126),
            14: (8, "Purchases", m["eu_g"].name, self._dt("2024-04-01"), partner, "", "", "", 1600, "", "", "", "", "", "", "", "", 1600, 336),
            15: (9, "Purchases", m["eu_s"].name, self._dt("2024-04-01"), partner, "", "", "", 2600, "", "", "", "", "", "", "", "", 2600, 546),
            16: (10, "Purchases", m["rc"].name, self._dt("2024-04-01"), partner, "", "", "", 500, "", "", "", "", "", "", 500, 105),
            17: ("", "", "", "", "", "", "", "Total"),
        })

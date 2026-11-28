from collections import defaultdict

from lxml import etree

from odoo import api, fields, models
from odoo.tools import float_compare, float_round
from odoo.tools.xml_utils import cleanup_xml_node


L10N_TR_ACCRUAL_REASON_SELECTION = [
    ("A", "Submitted within legal period"),
    ("B", "Submitted outside legal period"),
    ("C", "Additional Article 5 of Unemployment Insurance Law No. 4447"),
    ("D", "Change of document and/or law type"),
    ("E", "Force majeure"),
    ("F", "Retroactive wage differences due to collective labor agreement (by employer decision)"),
    ("G", "Retroactive wage differences due to Supreme Arbitration Board decision"),
    ("H", "Retroactive wage differences due to court decision enforcing collective labor agreement"),
    ("I", "Retroactive wage differences for uninsured or union-excluded employees (public/private)"),
    ("J", "Salaries paid late due to Ministry of Finance visa delay"),
    ("K", "Wages paid by employer during medical leave under collective agreement"),
    ("L", "Reinstatement decision by labor court or arbitrator"),
    ("M", "Payment to reinstated personnel due to administrative court decision"),
    ("N", "Retroactive wage payment to public workers by court or administrative decision"),
    ("O", "Inflation or other retroactive payments to workers transitioning from 4B to 4A status"),
    ("P", "Non-wage payments made when no contract exists or contract is suspended"),
    ("R", "Findings identified by SGK audits or workplace records"),
    ("S", "Investigations/audits by public inspectors"),
    ("T", "Documents or information provided by public institutions or banks"),
    ("U", "Official entry by SGK user (ex officio record)"),
]


class HrPayrollPaymentReportWizard(models.TransientModel):
    _inherit = "hr.payroll.payment.report.wizard"

    def _get_export_format_selection(self):
        selection = super()._get_export_format_selection()
        if 'TR' in self.env.companies.country_id.mapped('code'):
            selection.extend([
                ('muhsgk', '1003B (MPHB)'),
            ])
        return selection

    def _get_default_export_format(self):
        default = super()._get_default_export_format()
        if 'TR' in self.env.companies.country_id.mapped('code'):
            default = 'muhsgk'
        return default

    l10n_tr_accrual_reason = fields.Selection(
        selection=L10N_TR_ACCRUAL_REASON_SELECTION,
        string="Accrual Reason",
        default="A",
        help="The reason this payslip is created.",
    )

    def _get_slip_lines_totals(self):
        parameters_to_agg = ["l10n_tr_tax_exempt", "l10n_tr_stamp_tax_exempt"]

        totals_per_codes = self.env["hr.payslip.line"]._read_group(
            [("slip_id", "in", self.payslip_ids.ids)],
            ["slip_id.l10n_tr_payment_type_code", "code"],
            ["total:sum"],
        )

        # child_of to match the payslip's Categories['ALW'], which also sums the sub-categories
        allowance_totals_per_slip = dict(self.env['hr.payslip.line']._read_group(
            [
                ('slip_id', 'in', self.payslip_ids.ids),
                ('salary_rule_id.category_ids', 'child_of', self.env.ref("hr_payroll.ALW").id),
            ],
            ['slip_id'],
            ['total:sum'],
        ))

        res = {
            "totals_per_payment_code": defaultdict(lambda: defaultdict(lambda: 0)),
            "totals_per_code": defaultdict(lambda: 0),
            "missing_days": defaultdict(lambda: 0),
            "missing_day_reasons": defaultdict(set),
            "remote_days": defaultdict(lambda: 0),
            "allowance": allowance_totals_per_slip,
        }

        for payment_type_code, code, total in totals_per_codes:
            res["totals_per_code"][code] += total
            if payment_type_code:
                res["totals_per_payment_code"][payment_type_code][code] += total

        for payslip in self.payslip_ids:
            res["totals_per_payment_code"][payslip.l10n_tr_payment_type_code]["_count"] += 1
            for line in payslip.worked_days_line_ids:
                if not line.is_paid:
                    # Days outside the contract are declared through the hire and departure dates
                    if line.code != "000.00":
                        res["missing_days"][payslip] += line.number_of_days
                        if line.work_entry_type_id.external_code:
                            res["missing_day_reasons"][payslip].add(line.work_entry_type_id.external_code)
                if line.work_entry_type_id in payslip.struct_id.l10n_tr_remote_work_entry_type_ids:
                    res["remote_days"][payslip] += line.number_of_days

            # Scheduled days without any work entry, e.g. an attendance-tracked employee not showing up.
            # Without worked days (e.g. advance payslips), there is nothing to compare to.
            worked_days = payslip.worked_days_line_ids.filtered(lambda wd: not wd.work_entry_type_id.is_extra_hours)
            no_show_days = (payslip._l10n_tr_get_theoretical_work_days() - sum(worked_days.mapped("number_of_days"))) if worked_days else 0
            if float_compare(no_show_days, 0, precision_digits=2) > 0:
                res["missing_days"][payslip] += no_show_days
                # SGK code 15: absence (devamsizlik)
                res["missing_day_reasons"][payslip].add("15")

            for parameter in parameters_to_agg:
                value = (
                    self.env["hr.rule.parameter"]._get_parameter_from_code(
                        parameter, payslip.date_from, raise_if_not_found=False,
                    )
                    or 0
                )
                res["totals_per_code"][parameter] += value
                if payslip.l10n_tr_payment_type_code:
                    res["totals_per_payment_code"][payslip.l10n_tr_payment_type_code][parameter] += value

        return res

    @api.model
    def _get_muhsgk2_partner_vals(self, employee):
        trade_registry_category = self.env.ref("l10n_tr_nilvera_einvoice.res_partner_category_ticaretsicilno", raise_if_not_found=False)
        trade_registry_number = employee.work_contact_id.category_id.filtered(lambda c: c.parent_id.id == trade_registry_category.id)[:1].name if trade_registry_category else False
        return {
            "last_name": employee.l10n_tr_last_name,
            "first_name": employee.l10n_tr_first_name,
            "id_number": employee.identification_id,
            "trade_registry_number": trade_registry_number,
            "email": employee.work_email,
            "area_code": employee.private_state_id.code and employee.private_state_id.code.zfill(3),
            "phone_number": employee.work_phone,
        }

    def _get_muhsgk2_general_vals(self):
        date_start = self.payslip_run_id.date_start or self.payslip_ids[:1].date_from
        # code is an Integer: without a tax office it reads 0, which would be exported as a real code
        tax_office_code = ("l10n_tr_tax_office_id" in self.company_id._fields and self.company_id.l10n_tr_tax_office_id.code) or False  # noqa: OLS03028
        return {
                "administrative": {
                    "tax_office_code": tax_office_code,
                    "period": {
                        "type": "aylik",
                        "year": date_start and date_start.strftime("%Y"),
                        "month": date_start and date_start.strftime("%-m"),
                    },
                },
                "tax_payer": self._get_muhsgk2_partner_vals(
                    self.company_id.l10n_tr_tax_reponsible_id,
                ),
            }

    def _get_tax_base_declarations(self, totals):
        return [
            {
                "type_code": payment_type.zfill(3),
                "gross_amount": abs(aggs.get("GROSS", 0)),
                "withholding_amount": abs(aggs.get("BTNET", 0)),
            }
            for payment_type, aggs in totals["totals_per_payment_code"].items()
        ]

    def _get_working_employees(self, totals):
        return [
            {
                "employee_code": str(idx).zfill(3),
                "total_employees": aggs["_count"],
                "income_tax_base": abs(aggs.get("CURTAXABLE", 0)),
                "income_tax_withholding": abs(aggs.get("BTNET", 0)),
                "au_exempted_it": abs(aggs.get("l10n_tr_tax_exempt", 0)),
                "au_exempted_st": abs(aggs.get("l10n_tr_stamp_tax_exempt", 0)),
                "stamp_tax_withholding": abs(aggs.get("STAX", 0)),
            }
            for idx, (_payment_type, aggs) in enumerate(totals["totals_per_payment_code"].items())
        ]

    def _get_sgk_declarations(self, totals):
        res = []
        payslip_lines_values = self.payslip_ids._get_line_values(["BASIC", "CURTAXABLE", "BTAXNET", "BTNET", "STAX"])
        for payslip in self.payslip_ids:
            employee = payslip.employee_id

            entry_date = employee._get_first_contract_date(date_limit=payslip.date_to)
            entry_month = entry_day = False
            if entry_date and payslip.date_from <= entry_date <= payslip.date_to:
                entry_month = entry_date.strftime('%m')
                entry_day = entry_date.strftime('%d')

            departure_date = employee.current_version_id.departure_date
            departure_month = departure_day = False
            if departure_date and payslip.date_from <= departure_date <= payslip.date_to:
                departure_month = departure_date.strftime('%m')
                departure_day = departure_date.strftime('%d')

            # SGK counts calendar days: a full month is 30 days, otherwise the calendar days under
            # contract (e.g. from the hire date) minus the missing days, capped at 30
            missing_days = int(float_round(totals["missing_days"].get(payslip, 0), precision_digits=0, rounding_method="HALF-UP"))
            versions = employee._get_versions_with_contract_overlap_with_period(payslip.date_from, payslip.date_to)
            contract_start = max(payslip.date_from, min(versions.mapped("contract_date_start"), default=payslip.date_from))
            contract_ends = versions.mapped("contract_date_end")
            contract_end = min(payslip.date_to, max(contract_ends)) if contract_ends and all(contract_ends) else payslip.date_to
            contract_days = (contract_end - contract_start).days + 1
            if not missing_days and contract_days == (payslip.date_to - payslip.date_from).days + 1:
                days_worked = 30
            else:
                days_worked = max(min(30, contract_days - missing_days), 0)

            missing_day_reasons = totals["missing_day_reasons"].get(payslip, set()) if missing_days else set()
            # SGK code 12 stands for more than one missing day reason
            missing_day_reason = "12" if len(missing_day_reasons) > 1 else next(iter(missing_day_reasons), False)

            res.append(
                {
                    "document_nature": payslip.l10n_tr_document_nature,
                    "document_type": employee.l10n_tr_document_type,
                    "law": employee.l10n_tr_social_security_law,
                    "new_branch_code": payslip.company_id.l10n_tr_new_unit_code,
                    "old_branch_code": payslip.company_id.l10n_tr_old_unit_code,
                    "workplace_sequence_number": (payslip.company_id.l10n_tr_sgk_workspace_registration_no or "")[:7],
                    "workplace_city_code": employee.private_state_id.code and employee.private_state_id.code.zfill(3),
                    "workplace_agent_sequence_number": payslip.company_id.l10n_tr_sgk_intermediary_code,
                    "insured_registry": employee.l10n_tr_social_insurance_number,
                    "id_number": employee.identification_id,
                    "first_name": employee.l10n_tr_first_name,
                    "last_name": employee.l10n_tr_last_name,
                    "days_worked": days_worked,
                    "remote_work_days": totals["remote_days"].get(payslip, 0),
                    "earned_wage": abs(payslip_lines_values["BASIC"][payslip.id]["total"]),
                    "bonus_premium": abs(totals["allowance"].get(payslip, 0)),
                    "entry_day": entry_day,
                    "entry_month": entry_month,
                    "exit_day": departure_day,
                    "exit_month": departure_month,
                    "exit_reason": employee.current_version_id.departure_reason_id.name,
                    "missing_days": missing_days or False,
                    "missing_day_reason": missing_day_reason,
                    "occupation_code": employee.l10n_tr_occupational_code and employee.l10n_tr_occupational_code.replace(".", ""),
                    "worked_during_report": 0,
                    "accrual_reason": self.l10n_tr_accrual_reason,
                    "service_month": payslip.date_from.strftime("%m"),
                    "service_year": payslip.date_from.strftime("%Y"),
                    "related_period_tax_base": abs(
                        payslip_lines_values["CURTAXABLE"][payslip.id]["total"],
                    ),
                    "tax_discount": abs(payslip_lines_values["BTAXNET"][payslip.id]["total"]),
                    "tax_withholding": abs(payslip_lines_values["BTNET"][payslip.id]["total"]),
                    "au_exempted_it": abs(
                        self.env["hr.rule.parameter"]._get_parameter_from_code(
                            "l10n_tr_tax_exempt", payslip.date_from, raise_if_not_found=False,
                        )
                        or 0,
                    ),
                    "au_exempted_st": abs(
                        self.env["hr.rule.parameter"]._get_parameter_from_code(
                            "l10n_tr_stamp_tax_exempt", payslip.date_from, raise_if_not_found=False,
                        )
                        or 0,
                    ),
                    "stamp_tax_withholding": abs(payslip_lines_values["STAX"][payslip.id]["total"]),
                },
            )
        return res

    def _get_muhsgk2_special_vals(self, totals):
        return {
                "branch_number": self.company_id.id
                if self.company_id.parent_id
                else "000",
                "declaration_exists": "1",
                "tax_base_declarations": self._get_tax_base_declarations(totals),
                "total_gross_amount": abs(totals["totals_per_code"].get("GROSS", 0)),
                "total_withholding_amount": abs(totals["totals_per_code"].get("BTNET", 0)),
                "amount_after_exemption": abs(totals["totals_per_code"].get("BTNET", 0)),
                "working_employees": self._get_working_employees(totals),
                "tax_base": abs(totals["totals_per_code"].get("CURTAXABLE", 0)),
                "accrued_amount": abs(totals["totals_per_code"].get("BTNET", 0)),
                "offset": 0,
                "payable": abs(totals["totals_per_code"].get("BTNET", 0)),
                "refundable": 0,
                "payable_stamp_tax": abs(totals["totals_per_code"].get("STAX", 0)),
                "sgk_employee_info": self._get_sgk_declarations(totals),
            }

    def _generate_muhsgk_file(self):
        totals = self._get_slip_lines_totals()
        return {
            "general": self._get_muhsgk2_general_vals(),
            "special": self._get_muhsgk2_special_vals(totals),
        }

    def generate_payment_report(self):
        super().generate_payment_report()
        if self.export_format == "muhsgk":
            xml_str = self.env['ir.qweb']._render(
                self.env.ref('l10n_tr_hr_payroll.muhsgk_v2').id,
                self._generate_muhsgk_file(),
            )
            root = cleanup_xml_node(xml_str, remove_blank_text=True)
            payment_report = etree.tostring(root, pretty_print=True, encoding='ISO-8859-9', xml_declaration=True)
            date_start = self.payslip_run_id.date_start or self.payslip_ids[:1].date_from
            self._write_file(payment_report, ".xml", f"1003B (MPHB) - {date_start.strftime('%m-%Y')}")

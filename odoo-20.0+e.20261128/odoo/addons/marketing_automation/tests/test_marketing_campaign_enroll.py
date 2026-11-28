import calendar

from collections import defaultdict
from contextlib import nullcontext
from datetime import date, datetime, time
from dateutil.relativedelta import relativedelta
from freezegun import freeze_time
from unittest.mock import patch

from odoo import fields
from odoo.addons.base.tests.test_ir_cron import CronMixinCase
from odoo.addons.marketing_automation.tests.common import MarketingAutomationCommon
from odoo.exceptions import ValidationError
from odoo.tests import tagged, users
from odoo.tools import mute_logger


class MarketingCampaignEnrollCommon(MarketingAutomationCommon, CronMixinCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.campaign.write({
            'state': 'running',
        })
        cls.activity_begin_mail = cls._create_activity_mail(
            cls.campaign,
            user=cls.user_marketing_automation,
            act_values={
                'trigger_type': 'begin',
                'interval_number': 0, 'interval_type': 'hours',
            },
        )

        # Juanuary 02 to ease cross-months / cross-year checks // 2029 as 2028 is a leap year
        cls.date_reference = datetime(2029, 1, 2, 10, 15, 30)


@tagged("marketing_automation", "ma_enroll", "ma_enroll_action")
class TestMarketingCampaignAction(MarketingCampaignEnrollCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.mailing_lists = cls._create_mailing_list()

    @users('user_marketing_automation')
    def test_campaign_reset_values(self):
        campaign = self.campaign.with_user(self.env.user)
        campaign.write({
            "enroll_action_type": "subscribe",
            "enroll_type": "action",
            "mailing_list_ids": [(6, 0, self.mailing_lists[:2].ids)],
            "model_id": self.env['ir.model']._get_id('res.partner'),
        })
        campaign.flush_recordset()
        self.assertEqual(campaign.mailing_list_ids, self.mailing_lists[:2])

        campaign.write({"enroll_type": "domain"})
        campaign.flush_recordset()
        self.assertFalse(campaign.enroll_action_type, "Action type should be reset")
        self.assertFalse(campaign.mailing_list_ids, "Linked mailing lists should be reset")


@tagged("marketing_automation", "ma_enroll", "ma_enroll_date")
class TestMarketingCampaignAnniversary(MarketingCampaignEnrollCommon):
    """ Test anniversary-based enroll mode for campaigns. Based on a date(time)
    field, participants are enrolled once a year, on the anniversary of that
    date (same day and month, whatever the year), shifted by the campaign
    delay. """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()

        # 10 days: clearly apart from the one-day gaps between tested dates
        cls.campaign.write({
            'enroll_date_delay_number': 10,
            'enroll_date_delay_order': 'after',
            'enroll_date_delay_type': 'days',
            'enroll_date_field_id': cls.env['ir.model.fields']._get('mailing.contact', 'last_clicked_datetime').id,
            'enroll_type': 'anniversary',
            'state': 'running',
        })

        # contacts by anniversary (day and month of their date field). Tests
        # synchronize in 2028 (leap) to 2030; dates are in the past, in 2027,
        # unless suffixed:
        # * '_leap': 2024, past leap year: from March on, the day of year is
        #   shifted by one compared to other years;
        # * '_future': 2031, the year does not matter, even in the future.
        # Hours vary on purpose, they should not matter either.
        dates_by_anniversary = {
            'jan01_future': datetime(2031, 1, 1, 13, 23, 38),
            'feb28': datetime(2027, 2, 28, 6, 6, 21),
            'feb29_leap': datetime(2024, 2, 29, 7, 7, 22),  # 01/03 in non leap years
            'mar01': datetime(2027, 3, 1, 8, 8, 23),
            'mar01_leap': datetime(2024, 3, 1, 9, 9, 24),
            'mar02': datetime(2027, 3, 2, 12, 20, 35),
            'dec30_leap': datetime(2024, 12, 30, 8, 10, 25),  # day 365, as 31/12 in non leap years
            'dec31': datetime(2027, 12, 31, 5, 5, 20),
            'dec31_leap': datetime(2024, 12, 31, 14, 1, 2),  # day 366
        }
        cls.contacts_by_anniversary = {
            key: cls.env['mailing.contact'].create([
                {
                    'country_id': cls.test_countries[idx % len(cls.test_countries)].id,
                    'email': f'ma.test.contact.{idx}.{key}@example.com',
                    'last_clicked_datetime': dt,
                    'last_replied_datetime': False,
                    'name': f'MATest_{idx}_{key}',
                }
                for idx in range(2)
            ])
            for key, dt in dates_by_anniversary.items()
        }
        for contacts in cls.contacts_by_anniversary.values():
            cls.test_contacts += contacts

    @staticmethod
    def _get_anniversary(dt, year):
        """ Anniversary of ``dt`` in ``year``: same day and month, 29/02 being
        celebrated on 01/03 in non leap years. """
        if (dt.month, dt.day) == (2, 29) and not calendar.isleap(year):
            return date(year, 3, 1)
        return date(year, dt.month, dt.day)

    def test_assert_initial_values(self):
        """ Just ensure inherited / created test data validity """
        self.assertEqual(len(self.test_contacts), 28)
        self.assertEqual(len(self.test_contacts.filtered('last_clicked_datetime')), 18)

    @users('user_marketing_automation')
    def test_anniversary_check_fields(self):
        """ Check fields validity """
        campaign = self.campaign.with_user(self.env.user)
        test_field = self.env['ir.model.fields']._get('mailing.contact', 'last_clicked_datetime')
        test_field_partner = self.env['ir.model.fields']._get('res.partner', 'create_date')
        test_field_user_notstored = self.env['ir.model.fields']._get('res.users', 'offline_since')
        self.assertEqual(campaign.enroll_date_field_id, test_field)

        # model update -> invalid combination
        with self.assertRaises(ValidationError):
            campaign.write({'model_id': self.env['ir.model']._get_id('res.partner')})
        # field should be set
        with self.assertRaises(ValidationError):
            campaign.write({'enroll_date_field_id': False})
        # non stored field
        with self.assertRaises(ValidationError):
            campaign.write({
                'enroll_date_field_id': test_field_user_notstored.id,
                'model_id': self.env['ir.model']._get_id('res.users'),
            })
        # invalid model field
        with self.assertRaises(ValidationError):
            campaign.write({'enroll_date_field_id': test_field_partner.id})
        # not a date(time) field
        with self.assertRaises(ValidationError):
            campaign.write({'enroll_date_field_id': self.env['ir.model.fields']._get('mailing.contact', 'name').id})

        # invalid delay
        with self.assertRaises(ValidationError):
            campaign.write({'enroll_date_delay_number': -1})

        # reset (update me if necessary)
        reset_values = {
            'enroll_date_delay_number': 1,
            'enroll_date_delay_order': 'after',
            'enroll_date_delay_type': 'days',
            'enroll_date_field_id': test_field.id,
            'enroll_type': 'anniversary',
        }
        for update in ({'enroll_type': 'domain'}, {'enroll_type': 'on_demand'}):
            campaign.write(reset_values)
            self.assertEqual(campaign.enroll_date_field_id, test_field)
            campaign.write(update)
            for fname in [
                'enroll_date_field_id', 'enroll_date_delay_number', 'enroll_date_delay_order', 'enroll_date_delay_type',
            ]:
                self.assertFalse(campaign[fname], 'Date-based fields should have been reset')

    @users('user_marketing_automation')
    def test_anniversary_synchronize_participants_quick(self):
        """ Synchronization flow, the campaign delay being 10 days after: each
        step synchronizes 10 days after the anniversary it checks. Records are
        enrolled once a year, and again the next year. anniversary_dt is the
        anniversary, at the synchronization time. Synchronized by a Brussels
        user (manual sync), whose tz applies to date parts of datetime fields:
        31/12 23:15 UTC is already the next year in Brussels. """
        campaign = self.campaign.with_user(self.env.user).with_context(tz='Europe/Brussels')
        contacts_ba = self.contacts_by_anniversary

        for anniversary_dt, expected, label in [
            # leap year: 29/02 has its own day, 01/03 takes records dated in leap and non leap years alike
            (datetime(2028, 2, 29, 10, 15, 30), contacts_ba['feb29_leap'], '29/02, leap year'),
            (datetime(2028, 3, 1, 10, 15, 30), contacts_ba['mar01'] + contacts_ba['mar01_leap'], '01/03, leap year'),
            # end and start of year, synchronized in January, close to midnight UTC
            (datetime(2028, 12, 31, 23, 15, 30), contacts_ba['dec31'] + contacts_ba['dec31_leap'], '31/12'),
            (datetime(2028, 12, 31, 23, 45, 30), self.env['mailing.contact'], '31/12 again: already enrolled, for 2028 although synchronized in 2029'),
            (datetime(2029, 1, 1, 10, 15, 30), contacts_ba['jan01_future'], '01/01, date in the future'),
            # non leap year: 29/02 is celebrated on 01/03
            (datetime(2029, 3, 1, 10, 15, 30), contacts_ba['feb29_leap'] + contacts_ba['mar01'] + contacts_ba['mar01_leap'], '01/03, non leap year'),
            (datetime(2029, 3, 1, 11, 15, 30), self.env['mailing.contact'], '01/03 again: already enrolled this year'),
            (datetime(2029, 3, 2, 10, 15, 30), contacts_ba['mar02'], '02/03, non leap year'),
            # next year: enrolled again
            (datetime(2030, 3, 2, 10, 15, 30), contacts_ba['mar02'], '02/03, next year'),
        ]:
            # steps are chronological: a failing one may make the next ones fail too
            with self.subTest(label=label):
                with self.mock_datetime_and_now(anniversary_dt + relativedelta(days=10)), \
                     self.capture_triggers('marketing_automation.ir_cron_campaign_sync_participants') as captured_triggers_sync:
                    new = campaign._synchronize_participants()
                new_contacts = self.env['mailing.contact'].browse(new.mapped('res_id'))
                self.assertEqual(sorted(new_contacts.mapped('name')), sorted(expected.mapped('name')))
                self.assertEqual(set(new.mapped('anniversary_dt')), {anniversary_dt} if expected else set())
                self.assertEqual(len(captured_triggers_sync.records), 0, 'Done, nothing rescheduled')

    @users('user_marketing_automation')
    def test_anniversary_synchronize_participants_daily(self):
        """ Search the records matching the campaign around the anniversaries of
        the test data in 2028 (leap) and 2029, with 10 days after then 10 days
        before: on each anniversary + delay, and on the day before and after.
        Each record must match on its anniversary + delay only. With 10 days
        after: 31/12 records on 10/01, 29/02 ones on 10/03/2028 and on
        11/03/2029 (01/03 + 10 days). A record matched a day early or late, or
        not at all (e.g. 31/12 in a leap year) fails. """
        campaign = self.campaign.with_user(self.env.user)
        record_dts = [contacts[0].last_clicked_datetime for contacts in self.contacts_by_anniversary.values()]

        for delay_days in (10, -10):
            with self.subTest(delay_days=delay_days):
                campaign.write({
                    'enroll_date_delay_number': abs(delay_days),
                    'enroll_date_delay_order': 'after' if delay_days > 0 else 'before',
                })
                check_days = sorted({
                    self._get_anniversary(record_dt, year) + relativedelta(days=delay_days + shift)
                    for record_dt in record_dts
                    for year in (2028, 2029)
                    for shift in (-1, 0, 1)
                })

                matched_days = defaultdict(list)
                with freeze_time(check_days[0]) as frozen, \
                     patch.object(self.env.cr, 'now', fields.Datetime.now):
                    for day in check_days:
                        frozen.move_to(datetime.combine(day, time(10, 15, 30)))
                        for contact in self.env['mailing.contact'].search(campaign._get_campaign_domain()):
                            matched_days[contact].append(day.strftime('%d/%m/%Y'))

                # one comparison for all records: a failure lists every wrong one
                matched, expected = {}, {}
                for contacts in self.contacts_by_anniversary.values():
                    # check days may contain anniversaries of 2027 or 2030 (e.g. 31/12/2027 + 10 days)
                    expected_days = [
                        enroll_day.strftime('%d/%m/%Y')
                        for year in range(2027, 2031)
                        if (enroll_day := self._get_anniversary(contacts[0].last_clicked_datetime, year) + relativedelta(days=delay_days)) in check_days
                    ]
                    for contact in contacts:
                        matched[contact.name] = matched_days[contact]
                        expected[contact.name] = expected_days
                self.maxDiff = None
                self.assertEqual(matched, expected)

    @users('user_marketing_automation')
    def test_date_check_fields(self):
        """ Ensure base of date-based campaigns: actual date based check. """
        campaign = self.campaign.with_user(self.env.user)
        campaign.write({'enroll_type': 'date'})
        # should not reset when going from anniversary to date
        self.assertEqual(campaign.enroll_date_delay_number, 10)
        self.assertEqual(campaign.enroll_date_delay_order, 'after')
        self.assertEqual(campaign.enroll_date_delay_type, 'days')

    @users('user_marketing_automation')
    def test_date_synchronize_participants_quick(self):
        """ Ensure base of date-based campaigns: actual date based check. """
        campaign = self.campaign.with_user(self.env.user)
        campaign.write({'enroll_type': 'date'})
        # mar02 contacts are dated on 02/03/2027 12:20:35, campaign delay is 10 days after
        expected = self.contacts_by_anniversary['mar02']
        record_dt = datetime(2027, 3, 2, 12, 20, 35)

        # 9 days after the date: delay not reached
        with self.mock_datetime_and_now(record_dt + relativedelta(days=9)), \
             self.capture_triggers('marketing_automation.ir_cron_campaign_sync_participants') as captured_triggers_sync:
            new = campaign._synchronize_participants()
        self.assertFalse(new)
        self.assertEqual(len(captured_triggers_sync.records), 0, 'Done, nothing rescheduled')

        # 10 days after the date: enrolled
        with self.mock_datetime_and_now(record_dt + relativedelta(days=10)), \
             self.capture_triggers('marketing_automation.ir_cron_campaign_sync_participants') as captured_triggers_sync:
            new = campaign._synchronize_participants()
        self.assertEqual(sorted(new.mapped('res_id')), sorted(expected.ids))
        self.assertEqual(len(captured_triggers_sync.records), 0, 'Done, nothing rescheduled')

        # relaunch sync -> already enrolled contacts should not be enrolled again
        with self.mock_datetime_and_now(record_dt + relativedelta(days=10, hours=1)):
            new = campaign._synchronize_participants()
        self.assertFalse(new)

        # one year later -> should not be enrolled, wrong year
        with self.mock_datetime_and_now(record_dt + relativedelta(years=1, days=10)), \
             self.capture_triggers('marketing_automation.ir_cron_campaign_sync_participants') as captured_triggers_sync:
            new = campaign._synchronize_participants()
        self.assertFalse(new)


@tagged("marketing_automation", "ma_enroll")
class TestMarketingCampaignDomain(MarketingCampaignEnrollCommon):
    """ Test enroll_domain-based enroll mode for campaigns. It enrolls participants
    based on an input filtering domain. """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # add some more contacts for batch check
        cls.test_contacts += cls.env['mailing.contact'].create([
            {
                'country_id': cls.test_countries[idx % len(cls.test_countries)].id,
                'email': f'ma.test.contact.add.{idx}@example.com',
                'name': f'MATest_{idx + 10}',
            }
            for idx in range(30)
        ])

    def test_assert_initial_values(self):
        """ Just ensure inherited / created test data validity """
        self.assertEqual(len(self.test_contacts), 40)
        self.assertEqual(len(set(self.test_contacts.mapped('name'))), 40, 'Name is unique on all contacts')
        self.assertEqual(len(set(self.test_contacts.mapped('country_id'))), 4, 'Country is not unique')

    @users('user_marketing_automation')
    @mute_logger('odoo.addons.base.ir.ir_model', 'odoo.models')
    def test_domain_enroll_unique_field(self):
        test_contacts = self.test_contacts.with_user(self.env.user)
        # make email of first 10 repeated on 20+ and 30+ (aka: 2 duplicates / record for 10 first)
        # and void one value, to check support of Falsy values
        # for country, see in common.py: rotate on 1 Falsy + 4 countries
        for idx in range(10):
            test_contacts[20 + idx].write({'email': test_contacts[idx].email})
            test_contacts[30 + idx].write({'email': test_contacts[idx].email})
        (test_contacts[0] + test_contacts[20] + test_contacts[30]).write({'email': False})

        email_field = self.env['ir.model.fields']._get('mailing.contact', 'email')
        country_field = self.env['ir.model.fields']._get('mailing.contact', 'country_id')
        last_clicked_datetime_field = self.env['ir.model.fields']._get('mailing.contact', 'last_clicked_datetime')

        campaign = self.campaign.with_user(self.env.user)
        # note sorting of contact is name asc, id desc -> should be respected when searching for new participants
        for unique_field, should_raise, out_of_unique_vals, exp_records in [
            # char field: void value is kept
            (email_field, False, {'email': 'unique@example.com'}, test_contacts[:20]),
            # m2o field: void value is rejected (FIXME probably)
            (country_field, False, {'country_id': self.env.ref('base.ca').id}, test_contacts[1:5]),
            # datetime field: not supported
            (last_clicked_datetime_field, True, {}, test_contacts),
        ]:
            with self.subTest(fname=unique_field.name, ftype=unique_field.ttype):
                campaign.participant_ids.unlink()
                self.assertEqual(campaign.running_participant_count, 0)
                raiseIfInvalidField = self.assertRaises(ValidationError) if should_raise else nullcontext()
                with raiseIfInvalidField:
                    campaign.write({
                        'enroll_unique_field_id': unique_field.id,
                    })
                if should_raise:  # reset to default if testing invalid input
                    campaign.write({'enroll_unique_field_id': False})

                with self.mock_datetime_and_now(self.date_reference):
                    self._launch_campaign(campaign)
                self.assertEqual(campaign.running_participant_count, len(exp_records))
                self.assertEqual(sorted(campaign.participant_ids.mapped('res_id')), sorted(exp_records.ids))

                if should_raise:
                    continue

                # made unique again -> should be added in campaign
                test_contacts[-1].write(out_of_unique_vals)
                campaign._synchronize_participants()
                new_exp_records = exp_records + test_contacts[-1]
                self.assertEqual(campaign.running_participant_count, len(new_exp_records))
                self.assertEqual(sorted(campaign.participant_ids.mapped('res_id')), sorted(new_exp_records.ids))

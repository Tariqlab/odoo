# -*- coding: utf-8 -*-
# Part of Odoo. See LICENSE file for full copyright and licensing details.

from odoo import Command, exceptions
from odoo.addons.knowledge.tests.common import KnowledgeArticlePermissionsCase
from odoo.addons.mail.tests.common import mail_new_test_user
from odoo.tests.common import tagged, users
from odoo.tools import mute_logger


@tagged('knowledge_acl')
@tagged('at_install', '-post_install')  # LEGACY at_install
class TestKnowledgeSecurity(KnowledgeArticlePermissionsCase):
    """ Tests ACLs and low level access on models. Do not test the internals
    of permission computation as those are done in another test suite. Here
    we rely on them to check the create/read/write/unlink access checks. """

    @classmethod
    def setUpClass(cls):
        """ Add some test users for security / groups check """
        super().setUpClass()

        cls.user_erp_manager = mail_new_test_user(
            cls.env,
            company_id=cls.company_admin.id,
            country_id=cls.env.ref('base.be').id,
            groups='base.group_erp_manager',
            login='user_erp_manager',
            name='Emmanuel Erp Manager',
            notification_type='inbox',
            signature='--\nEmmanuel'
        )

    @mute_logger('odoo.addons.base.models.ir_access')
    @users('user_public')
    def test_models_as_public(self):
        # ARTICLE
        with self.assertRaises(exceptions.AccessError, msg='ACLs: No article access to public'):
            self.env['knowledge.article'].search([])

        # FAVORITES
        with self.assertRaises(exceptions.AccessError, msg='ACLs: No favorite access to public'):
            self.env['knowledge.article.favorite'].search([])

        # MEMBERS
        with self.assertRaises(exceptions.AccessError, msg='ACLs: No member access to public'):
            self.env['knowledge.article.member'].search([])

        # COVERS
        with self.assertRaises(exceptions.AccessError, msg='ACLs: no cover access to public'):
            self.env['knowledge.cover'].search([])

    @mute_logger('odoo.addons.base.models.ir_access')
    @users('portal_test')
    def test_models_as_portal(self):
        article_root = self.article_roots[0].with_env(self.env)

        # ARTICLES
        with self.assertRaises(exceptions.AccessError,
                               msg="ACLs: No access given to portal"):
            article_root.body  # access body should trigger acls

        article_shared = self.article_roots[2].with_env(self.env)
        with self.assertRaises(exceptions.AccessError,
                               msg="ACLs: Internal permission 'none', not for portal"):
            article_shared.body  # access body should trigger acls

        article_accessible = self.article_write_contents[2].with_env(self.env)
        self.assertEqual(article_accessible.body, '<p>Writable Subarticle through inheritance</p>',
                        "ACLs: should be accessible due to explicit 'read' member permission")
        self.assertTrue(article_accessible.is_user_favorite)

        new_article = self.env["knowledge.article"].create({
            "article_member_ids": [
                (0, 0, {
                    "partner_id": self.env.user.partner_id.id,
                    "permission": "write",
                }),
            ],
            "name": "New Article",
            "internal_permission": "none",
        })
        self.assertTrue(new_article)

        self.env.ref("knowledge.rule_knowledge_article_users_write").sudo().operation = 'u'
        with self.assertRaises(exceptions.AccessError):
            self.env["knowledge.article"].create({
                "name": "New Article",
                "internal_permission": "none",
            })

        # FAVORITES
        favs = self.env['knowledge.article.favorite'].search([])
        self.assertEqual(len(favs), 1)
        self.assertEqual(favs.article_id, article_accessible)
        sudo_favorites = self.article_roots.favorite_ids.with_env(self.env)
        self.assertEqual(len(sudo_favorites), 2)
        with self.assertRaises(exceptions.AccessError,
                               msg='ACLs: Breaking rule for portal'):
            sudo_favorites.mapped('user_id')  # access body should trigger acls

        # MEMBERS
        my_members = self.env['knowledge.article.member'].search([])
        self.assertEqual(len(my_members), 5)
        self.assertEqual(
            my_members, (
                self.article_read_contents[0] |
                self.article_read_contents[1] |
                self.article_write_contents[2] |
                new_article
            ).article_member_ids,
            msg="Portal can read all members from articles he has access to"
        )
        sudo_members = self.article_roots.article_member_ids.with_env(self.env)
        with self.assertRaises(exceptions.AccessError,
                               msg='Breaking rule for portal'):
            sudo_members.mapped('partner_id')  # access body should trigger acls

        # COVERS
        with self.assertRaises(exceptions.AccessError,
                               msg="ACLs: No cover access to portal"):
            self.env['knowledge.cover'].search([])

        # HOME PAGE ACTION: entry point of the portal webclient, its groups have
        # to list the portal one (see ``ir_actions_data.xml``)
        action = self.env.ref('knowledge.ir_actions_server_knowledge_home_page').run()
        self.assertEqual(action['res_model'], 'knowledge.article',
                         "ACLs: portal can run the Knowledge home page action")

    @mute_logger('odoo.models.unlink')
    @users('user_erp_manager')
    def test_models_as_erp_manager(self):
        self.assertTrue(self.env.user.has_group('base.group_erp_manager'))
        self.assertFalse(self.env.user.has_group('base.group_system'))

        article_writable = self.article_roots[0].with_env(self.env)
        article_writable.body  # access body should trigger acls
        article_readable = self.article_roots[1].with_env(self.env)
        article_readable.body  # access body should trigger acls
        self.assertTrue(article_readable.user_has_access)
        self.assertTrue(article_readable.user_can_read)
        self.assertFalse(article_readable.user_has_write_access)
        self.assertFalse(article_readable.user_can_write)

        # ARTICLE: CREATE: cannot create a private article for another user
        with self.assertRaises(exceptions.AccessError, msg='Erp Managers behave like internal users'):
            _other_private = self.env['knowledge.article'].create({
                'article_member_ids': [(0, 0, {
                    'partner_id': self.partner_employee.id,
                    'permission': 'write',
                })],
                'internal_permission': 'none',
                'name': 'Private for Employee',
            })

    @mute_logger('odoo.models.unlink')
    @users('admin')
    def test_models_as_system(self):
        self.assertTrue(self.env.user.has_group('base.group_system'))

        article_roots = self.article_roots.with_env(self.env)
        article_roots.mapped('body')  # access body should trigger acls
        article_hidden = self.article_read_contents[3].with_env(self.env)
        article_hidden.body  # access body should trigger acls
        article_readable = self.article_roots[1].with_env(self.env)
        article_readable.body  # access body should trigger acls
        self.assertTrue(article_readable.user_has_access)
        self.assertTrue(article_readable.user_can_read)
        self.assertFalse(article_readable.user_has_write_access)
        self.assertTrue(article_readable.user_can_write)

        # ARTICLE: CREATE/READ
        # create a private article for another user
        other_private = self.env['knowledge.article'].create({
            'article_member_ids': [(0, 0, {
                'partner_id': self.partner_employee.id,
                'permission': 'write',
            })],
            'internal_permission': 'none',
            'name': 'Private for Employee',
        })
        self.assertMembers(other_private, 'none', {self.partner_employee: 'write'})
        self.assertEqual(other_private.category, 'private')
        self.assertTrue(other_private.user_can_write, 'Can write ACL-like is True, system can do everything')
        self.assertFalse(other_private.user_has_write_access, 'Can write based on permission is False but can perform write due to ACLs')
        other_private.write({'name': 'Admin can do everything'})

        # create a child to it
        other_private_child = self.env['knowledge.article'].create({
            'name': 'Child of Private for Employee',
            'parent_id': other_private.id,
        })
        self.assertMembers(other_private_child, False, {})
        self.assertEqual(other_private_child.article_member_ids.partner_id, self.env['res.partner'])
        self.assertEqual(other_private_child.category, 'private')
        self.assertTrue(other_private_child.user_can_write, 'Can write ACL-like is True, system can do everything')
        self.assertFalse(other_private_child.user_has_write_access, 'Can write based on permission is False but can perform write due to ACLs')

        # ARTICLE: WRITE
        other_private.write({'name': 'Can Update'})
        other_private_child.write({'name': 'Can Also Update'})

        # FAVORITES: CREATE/READ/UNLINK
        other_private_child.action_toggle_favorite()
        self.assertTrue(other_private_child.is_user_favorite)
        favorite_rec = self.env['knowledge.article.favorite'].search([('article_id', '=', other_private_child.id)])
        favorite_rec.unlink()
        self.assertFalse(other_private_child.is_user_favorite)

        # MEMBERS: CREATE/READ/UNLINK
        members = other_private.article_member_ids
        self.assertEqual(members.partner_id, self.partner_employee)
        new_member = self.env['knowledge.article.member'].create({
            'article_id': other_private.id,
            'partner_id': self.partner_employee2.id,
            'permission': 'read',
        })
        members = other_private.article_member_ids
        self.assertEqual(members.partner_id, self.partner_employee + self.partner_employee2)
        new_member.write({'permission': 'write'})
        members.filtered(lambda m: m.partner_id == self.partner_employee).unlink()
        members = other_private.article_member_ids
        self.assertEqual(members, new_member)
        self.assertEqual(members.partner_id, self.partner_employee2)

        # COVERS
        cover = self._create_cover()
        cover.write({'attachment_url': '/'})
        self.assertEqual(cover.attachment_url, '/')
        cover.unlink()

    @mute_logger('odoo.addons.base.models.ir_access', 'odoo.models.unlink')
    @users('employee')
    def test_models_as_user(self):
        article_roots = self.article_roots.with_env(self.env)

        # ARTICLES
        article_roots.mapped('body')  # access body should trigger acls
        article_roots[0].write({'name': 'Hacked (or not)'})
        with self.assertRaises(exceptions.AccessError,
                               msg="ACLs: 'read' internal permission"):
            article_roots[1].write({'name': 'Hacked'})
        with self.assertRaises(exceptions.AccessError,
                               msg="ACLs: 'read' member permission"):
            article_roots[2].write({'name': 'Hacked'})

        article_hidden = self.article_read_contents[3].with_env(self.env)
        with self.assertRaises(exceptions.AccessError,
                               msg="ACLs: 'none' internal permission"):
            article_hidden.body  # access body should trigger acls

        new_article = self.env["knowledge.article"].create({
            "article_member_ids": [
                (0, 0, {
                    "partner_id": self.env.user.partner_id.id,
                    "permission": "write",
                }),
            ],
            "name": "New Article",
        })
        self.assertTrue(new_article)

        self.env.ref("knowledge.rule_knowledge_article_users_write_1").sudo().operation = 'u'
        with self.assertRaises(exceptions.AccessError):
            self.env["knowledge.article"].create({
                "name": "New Article",
            })

        # FAVORITES
        my_favs = self.env['knowledge.article.favorite'].search([])
        self.assertEqual(
            my_favs,
            self.articles_all.favorite_ids.filtered(lambda f: f.user_id == self.env.user),
            'Favorites: employee should see its own favorites'
        )
        my_favs.mapped('user_id')  # access body should trigger acls
        my_favs.write({'sequence': 0})
        with self.assertRaises(exceptions.AccessError,
                               msg="ACLs: should not be used to change article/user"):
            my_favs[0].write({'article_id': article_roots[0].id})
        with self.assertRaises(exceptions.AccessError,
                               msg="ACLs: should not be used to change article/user"):
            my_favs[0].write({'user_id': self.user_portal.id})

        # MEMBERS
        my_members = self.env['knowledge.article.member'].search([('article_id', 'in', self.article_roots.ids)])
        self.assertEqual(len(my_members), 4)
        self.assertEqual(
            my_members,
            self.article_roots.article_member_ids,
            'Members: employee should memberships of visible '
        )
        # remove employee from Shared root, check they cannot read those members
        self.article_roots[2].article_member_ids.filtered(lambda m: m.partner_id == self.partner_employee).unlink()
        my_members = self.env['knowledge.article.member'].search([('article_id', 'in', self.article_roots.ids)])
        self.assertEqual(len(my_members), 2)
        self.assertEqual(
            my_members,
            (self.article_roots[1] + self.article_roots[3]).article_member_ids,
            'Members: employee should see its own memberships'
        )
        my_members.mapped('partner_id')  # access body should trigger acls
        with self.assertRaises(exceptions.AccessError,
                               msg="ACLs: no ACLs for write for user"):
            my_members.write({'permission': 'write'})

        # COVERS
        cover = self._create_cover()
        cover.write({'attachment_url': '/'})
        self.assertEqual(cover.attachment_url, '/')
        cover.unlink()

    @mute_logger('odoo.addons.base.models.ir_access')
    @users('employee')
    def test_create_private_article_with_message(self):
        target_article = self.article_read_contents[3]
        message = target_article.with_user(self.user_admin).message_post(
            body='Original message',
        ).with_user(self.env.user)

        with self.assertRaises(exceptions.AccessError):
            message.write({'body': 'Updated message'})

        with self.assertRaises(exceptions.AccessError):
            self.env['knowledge.article'].create({
                'name': 'Private Article',
                'internal_permission': 'none',
                'article_member_ids': [Command.create({
                    'partner_id': self.env.user.partner_id.id,
                    'permission': 'write',
                })],
                'message_ids': [Command.update(message.id, {
                    'body': 'Updated message',
                })],
            })

        self.assertEqual(
            message.with_user(self.user_admin).body,
            '<p>Original message</p>',
        )

    @mute_logger('odoo.addons.base.models.ir_model', 'odoo.addons.base.models.ir_rule')
    @users('employee')
    def test_models_as_user_copy(self):
        article_hidden = self.article_read_contents[3].with_env(self.env)
        with self.assertRaises(exceptions.AccessError,
                               msg="ACLs: 'none' internal permission"):
            article_hidden.body  # access body should trigger acls

        with self.assertRaises(exceptions.AccessError,
                               msg="ACLs: copy should not allow to access hidden articles"):
            _new_article = article_hidden.copy()

        article_root_readonly = self.article_roots[0].with_env(self.env)
        with self.assertRaises(exceptions.AccessError,
                               msg="ACLs: copy should not allow to duplicate other people members"):
            _new_article = article_root_readonly.copy()

    @mute_logger('odoo.addons.base.models.ir_access')
    @users('employee')
    def test_knowledge_cover_access(self):
        article_hidden_1, article_hidden_2, article_readonly, article_writable = self.env['knowledge.article'].sudo().create([
            {
                'internal_permission': 'none',
                'name': 'Secret RPGs',
                'parent_id': self.article_headers[1].id,
            },
        ] * 2 + [
            {'internal_permission': 'read', 'parent_id': self.article_headers[1].id},
            {'internal_permission': 'write'},
        ])

        attachments = self.env['ir.attachment'].sudo().create([{
            'name': 'pixel',
            'raw': 'R0lGODlhAQABAIAAAP///wAAACwAAAAAAQABAAACAkQBADs=',
            'res_id': res_id,
            'res_model': res_model,
        } for res_id, res_model in [(0, 'knowledge.cover'), (0, 'knowledge.cover'), (article_hidden_2.id, "knowledge.article"), (0, 'knowledge.cover')]])

        cover_hidden, cover_writable, cover_readonly = self.env['knowledge.cover'].sudo().create([
            {'attachment_id': attachments[0].id},
            {'attachment_id': attachments[1].id},
            {'attachment_id': attachments[3].id},
        ])
        article_hidden_1.cover_image_id = cover_hidden
        article_readonly.cover_image_id = cover_readonly
        article_writable.cover_image_id = cover_writable
        cover_hidden_url = cover_hidden.attachment_url

        article_hidden_1 = article_hidden_1.sudo(False)
        article_readonly = article_readonly.sudo(False)
        article_writable = article_writable.sudo(False)
        cover_hidden = cover_hidden.sudo(False)
        cover_readonly = cover_readonly.sudo(False)
        cover_writable = cover_writable.sudo(False)
        attachment_hidden, attachment_writable, _attachment, attachment_readonly = attachments.sudo(False)
        self.env.invalidate_all()

        self.assertTrue(cover_writable.attachment_url)
        self.assertEqual(attachment_writable.name, 'pixel')
        cover_writable.write({'attachment_id': attachments[1].id})
        attachment_writable.name = 'pixel'

        article_readonly.body
        self.assertTrue(cover_readonly.attachment_url)
        self.assertEqual(attachment_readonly.name, 'pixel')
        with self.assertRaises(exceptions.AccessError):
            cover_readonly.write({'attachment_id': attachments[3].id})
        with self.assertRaises(exceptions.AccessError):
            cover_readonly.unlink()
        with self.assertRaises(exceptions.AccessError):
            attachment_readonly.name = 'pixel'

        with self.assertRaises(exceptions.AccessError):
            article_hidden_1.body
        with self.assertRaises(exceptions.AccessError):
            cover_hidden.attachment_url
        with self.assertRaises(exceptions.AccessError):
            attachment_hidden.name

        groups = self.env['knowledge.cover'].formatted_read_group(
            [('id', 'in', (cover_hidden | cover_writable).ids)],
            ['attachment_url'],
        )
        self.assertEqual([group['attachment_url'] for group in groups], [cover_writable.attachment_url])

        with self.assertRaises(exceptions.AccessError):
            cover_hidden.write({'attachment_id': attachments[0].id})
        with self.assertRaises(exceptions.AccessError):
            cover_hidden.unlink()

        with self.assertRaises(exceptions.AccessError):
            cover_writable.article_ids = article_hidden_2.ids

        with self.assertRaises(exceptions.AccessError):
            self.env['knowledge.cover'].create({
                'attachment_id': attachments[2].id,
                'article_ids': article_writable.ids,
            })

        with self.assertRaises(exceptions.AccessError):
            cover_writable.attachment_id = attachments[2].id

        cover_hidden.invalidate_recordset()
        self.assertTrue(cover_hidden.sudo().exists())
        self.assertEqual(cover_hidden.sudo().attachment_url, cover_hidden_url)
        self.assertEqual(article_hidden_1.sudo().cover_image_id, cover_hidden)
        self.assertTrue(cover_readonly.sudo().exists())
        self.assertEqual(article_readonly.sudo().cover_image_id, cover_readonly)

        article_readonly.sudo().cover_image_id = cover_writable
        self.assertTrue(cover_writable.attachment_url)
        with self.assertRaises(exceptions.AccessError):
            cover_writable.write({'attachment_id': attachments[1].id})
        with self.assertRaises(exceptions.AccessError):
            cover_writable.unlink()
        self.assertEqual(attachment_writable.name, 'pixel')
        with self.assertRaises(exceptions.AccessError):
            attachment_writable.name = 'pixel'

        cover_hidden.invalidate_recordset()
        with self.assertRaises(exceptions.AccessError):
            article_writable.cover_image_id = cover_hidden.id

        with self.assertRaises(exceptions.AccessError):
            self.env['knowledge.article'].create({
                'name': 'My Article',
                'cover_image_id': cover_hidden.id,
            })

        with self.assertRaises(exceptions.AccessError):
            self.env['knowledge.article'].with_context(default_cover_image_id=cover_hidden.id).create({
                'name': 'My Article',
            })

        # covers of archived articles keep the article access rules
        article_readonly.sudo().cover_image_id = cover_readonly
        article_hidden_1.sudo().action_send_to_trash()
        article_writable.action_send_to_trash()
        self.env.invalidate_all()

        with self.assertRaises(exceptions.AccessError):
            cover_hidden.attachment_url
        with self.assertRaises(exceptions.AccessError):
            attachment_hidden.name
        self.assertFalse(self.env['knowledge.cover'].search([('id', '=', cover_hidden.id)]))
        with self.assertRaises(exceptions.AccessError):
            cover_hidden.unlink()
        with self.assertRaises(exceptions.AccessError):
            self.env['knowledge.article'].create({'name': 'My Article'}).cover_image_id = cover_hidden.id

        self.assertEqual(self.env['knowledge.cover'].search([('id', '=', cover_writable.id)]), cover_writable)
        self.assertTrue(cover_writable.attachment_url)

        # covers without article are only accessible by their creator
        attachment_other = self.env['ir.attachment'].sudo().create({
            'raw': 'R0lGODlhAQABAIAAAP///wAAACwAAAAAAQABAAACAkQBADs=',
            'name': 'pixel',
            'res_id': 0,
            'res_model': 'knowledge.cover',
        })
        cover_other = self.env['knowledge.cover'].with_user(self.user_employee2).sudo().create({'attachment_id': attachment_other.id})
        cover_other, attachment_other = cover_other.with_env(self.env), attachment_other.with_env(self.env)
        self.env.invalidate_all()
        with self.assertRaises(exceptions.AccessError):
            cover_other.attachment_url
        with self.assertRaises(exceptions.AccessError):
            attachment_other.name
        with self.assertRaises(exceptions.AccessError):
            cover_other.unlink()

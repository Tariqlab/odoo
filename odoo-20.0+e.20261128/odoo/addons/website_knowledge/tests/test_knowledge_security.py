# -*- coding: utf-8 -*-
# Part of Odoo. See LICENSE file for full copyright and licensing details.

from odoo import exceptions
from odoo.addons.knowledge.tests.common import KnowledgeCommonWData
from odoo.tests.common import tagged, users
from odoo.tools import mute_logger


@tagged('knowledge_acl')
@tagged('at_install', '-post_install')  # LEGACY at_install
class TestWKnowledgeSecurity(KnowledgeCommonWData):

    @mute_logger('odoo.addons.base.models.ir_access')
    @users('portal_test')
    def test_knowledge_cover_access_as_portal(self):
        """ Portal users can never write / unlink covers, even when they can read the article. """
        article_hidden = self.article_shared
        article_readonly = self.shared_children[1]
        attachments = self.env['ir.attachment'].sudo().create([{
            'name': 'pixel',
            'raw': 'R0lGODlhAQABAIAAAP///wAAACwAAAAAAQABAAACAkQBADs=',
            'res_id': 0,
            'res_model': 'knowledge.cover',
        }] * 2)
        cover_hidden, cover_readonly = self.env['knowledge.cover'].sudo().create([
            {'attachment_id': attachment.id} for attachment in attachments
        ])
        article_hidden.cover_image_id = cover_hidden
        article_readonly.cover_image_id = cover_readonly

        cover_hidden, cover_readonly = (cover_hidden | cover_readonly).with_env(self.env)
        self.env.invalidate_all()

        # share users never have write access (sudo to search on all articles, with the current user)
        Article = self.env['knowledge.article'].sudo().with_context(active_test=False)
        self.assertEqual(Article.search([('user_has_write_access', '=', False)]), Article.search([]))
        self.assertFalse(Article.search([('user_has_write_access', '=', True)]))

        for cover in (cover_hidden, cover_readonly):
            with self.assertRaises(exceptions.AccessError):
                cover.write({'attachment_id': cover.sudo().attachment_id.id})

            with self.assertRaises(exceptions.AccessError):
                cover.unlink()

        covers = (cover_hidden | cover_readonly).sudo()
        self.assertEqual(covers.exists(), covers)

    @mute_logger('odoo.addons.base.models.ir_access')
    @users('user_public')
    def test_models_as_public(self):
        """ Test publish flag giving read access to articles """
        article_shared = self.article_shared.with_env(self.env)
        with self.assertRaises(exceptions.AccessError,
                               msg="ACLs: Internal permission 'none', not for public"):
            article_shared.body  # access body should trigger acls

        article_shared.sudo().website_published = True
        article_shared.body  # access body should not trigger acls
        self.assertFalse(article_shared.is_user_favorite)

        # FAVOURITE
        with self.assertRaises(exceptions.AccessError, msg='ACLs: No favorite access to public'):
            self.env['knowledge.article.favorite'].search([])

        # STAGE
        with self.assertRaises(exceptions.AccessError, msg='ACLs: No stage access to public'):
            self.env['knowledge.article.stage'].search([])

    @mute_logger('odoo.addons.base.models.ir_access')
    @users('portal_test')
    def test_models_as_portal(self):
        """ Test publish flag giving read access to articles """
        article_shared = self.article_shared.with_env(self.env)
        with self.assertRaises(exceptions.AccessError,
                               msg="ACLs: Internal permission 'none', not for portal"):
            article_shared.body  # access body should trigger acls

        # stages are not readable as the article is not accessible
        self.assertEqual(self.env['knowledge.article.stage'].search_count([]), 0)
        article_shared.sudo().website_published = True
        # should be able to read both stages as the article is published
        self.assertEqual(self.env['knowledge.article.stage'].search_count([]), 2)
        article_shared.body  # access body should trigger acls
        self.assertFalse(article_shared.is_user_favorite)

        # Read access gives access to favorite toggling
        article_shared.action_toggle_favorite()
        article_shared.invalidate_model(['is_user_favorite'])
        self.assertTrue(article_shared.is_user_favorite)

    @mute_logger('odoo.addons.base.models.ir_access')
    @users('employee')
    def test_models_as_user(self):
        """ Test publish flag giving read access to articles """
        article_hidden = self.private_children[0].with_env(self.env)
        attachment = self.env['ir.attachment'].sudo().create({
            'raw': 'R0lGODlhAQABAIAAAP///wAAACwAAAAAAQABAAACAkQBADs=',
            'name': 'pixel',
            'res_id': 0,
            'res_model': 'knowledge.cover',
        })
        cover = self.env['knowledge.cover'].sudo().create({'attachment_id': attachment.id}).sudo(False)
        article_hidden.sudo().cover_image_id = cover
        with self.assertRaises(exceptions.AccessError,
                               msg="ACLs: 'none' internal permission"):
            article_hidden.body  # access body should trigger acls
        with self.assertRaises(exceptions.AccessError):
            cover.attachment_url

        # stages are not readable as the article is not accessible but the user has access to 2 stages originally
        self.assertEqual(self.env['knowledge.article.stage'].search_count([]), 2)
        article_hidden.sudo().website_published = True
        self.env.invalidate_all()
        # should be able to read both stages as the article is published
        self.assertEqual(self.env['knowledge.article.stage'].search_count([]), 4)
        article_hidden.body  # access body should trigger acls
        self.assertFalse(article_hidden.is_user_favorite)

        # The cover of a published article can be read and used
        self.assertTrue(cover.attachment_url)
        article = self.env['knowledge.article'].create({'name': 'My Article', 'cover_image_id': cover.id})
        self.assertEqual(article.cover_image_id, cover)

        # Read access gives access to favorite toggling
        article_hidden.action_toggle_favorite()
        article_hidden.invalidate_model(['is_user_favorite'])
        self.assertTrue(article_hidden.is_user_favorite)

    @users('employee')
    def test_sidebar_published_shared_article(self):
        """ A published article is readable by every internal user, but a
        shared one is only listed in the sidebar of its members, even when
        "Show in workspace" was "Everyone" before it left the workspace, or
        is forced afterwards. """
        Articles = self.env['knowledge.article']
        cases = [
            ('Left Workspace', [{'internal_permission': 'none'}]),
            ('Flag Forced', [{'internal_permission': 'none'}, {'is_article_visible_by_everyone': True}]),
        ]
        for case, vals_list in cases:
            with self.subTest(case=case):
                article = Articles.article_create(title=case, is_private=False)
                article.write({'is_article_visible_by_everyone': True})
                article._add_members(self.partner_employee2, 'read')

                for vals in vals_list:
                    article.write(vals)

                article.sudo().website_published = True
                self.assertEqual(article.category, 'shared')

                self.assertTrue(article.with_user(self.user_employee_manager).user_can_read)  # readable as published
                non_member_sidebar = Articles.with_user(self.user_employee_manager).get_sidebar_articles()
                self.assertNotIn(article.id, [a['id'] for a in non_member_sidebar['articles']])

                member_sidebar = Articles.with_user(self.user_employee2).get_sidebar_articles()
                self.assertIn(article.id, [a['id'] for a in member_sidebar['articles']])

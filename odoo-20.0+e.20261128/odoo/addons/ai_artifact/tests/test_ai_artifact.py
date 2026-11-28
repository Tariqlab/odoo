# Part of Odoo. See LICENSE file for full copyright and licensing details.

import base64
import io
import json
from textwrap import dedent
from unittest.mock import patch

from PIL import Image

from odoo.exceptions import AccessError
from odoo.tests import tagged
from odoo.tools.pdf import OdooPdfFileReader, OdooPdfFileWriter

from odoo.addons.ai.models.ir_actions_server import IrActionsServer
from odoo.addons.ai.tests.common import TestAICallbackCommon
from odoo.addons.ai_artifact.models.ai_session_artifact import MAX_ARTIFACT_PREVIEW_CHARS, get_artifact_preview
from odoo.addons.base.tests.files import PDF_B64, PDF_RAW, PNG_B64, PNG_RAW


@tagged('post_install', '-at_install')
class TestAIArtifact(TestAICallbackCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.large_payload = 'Large tool output ' + 'x' * 1000
        cls.confirmed_payload = 'Confirmed tool output ' + 'y' * 1000
        cls.small_tool, cls.large_tool, cls.confirm_tool = cls.env['ir.actions.server'].create([{
            'name': name,
            'ai_tool_name': name,
            'model_id': cls.env['ir.model']._get_id('ai.tool'),
            'state': 'code',
            'use_in_ai': True,
            'code': code,
        } for name, code in [
            ('small_tool', "ai['result'] = 'small'"),
            ('large_tool', f"ai['result'] = {cls.large_payload!r}"),
            ('confirm_tool', dedent(f"""
                if not ai['tool_request_confirmed']:
                    ai['user_input_request'] = {{
                        'type': 'confirmation', 'body': 'Proceed?',
                        'choices': [{{'label': 'Yes', 'value': 'confirm_once'}}],
                    }}
                else:
                    ai['result'] = {cls.confirmed_payload!r}
            """)),
        ]])
        cls.hydration_tool = cls.env.ref('ai_artifact.ir_actions_server_hydrate_artifact')
        cls.env['ir.config_parameter'].sudo().set_int('ai.tool_result_storage_threshold_bytes', 512)

    def _assert_ephemeral_payload(self, messages, payload):
        self.assertNotIn(payload, json.dumps(messages[:-1]), 'Full payloads must stay out of durable history')
        self.assertIn(payload, json.dumps(messages[-1]), 'Active payloads must be available in request-only context')

    def test_tool_result_lifecycle(self):
        """Large results stay retrievable without enlarging later exchanges or duplicating storage."""
        session = self._create_ai_session(self.agent)
        with (
            self.mock_default_tools(self.small_tool | self.large_tool),
            self.mock_callback_completions([
                [*self.mock_tool_response(self.large_tool), *self.mock_tool_response(self.small_tool)],
                self.mock_text_response('Done'),
            ]) as transport,
        ):
            self._post_user_message_on_session(session, 'Run both tools')
        self.assertNotIn(
            self.hydration_tool.ai_tool_name,
            [tool['name'] for tool in transport.call_args_list[0].args[2]['tools']],
        )
        messages = transport.call_args.args[2]['messages']
        self._assert_ephemeral_payload(messages, self.large_payload)
        self.assertEqual(messages[-2]['content'][1]['result'], self.mock_text_response('small'))
        artifact = self.env['ai.session.artifact'].search([('ai_session_id', '=', session.id)])
        self.assertEqual(len(artifact), 1)
        self.assertEqual(artifact.payload, self.mock_text_response(self.large_payload))
        self.assertIn('Tool result from large_tool', artifact.preview)
        self.assertEqual(
            session._get_history()[-2]['content'][0]['result'][0]['metadata'],
            {'artifact_id': artifact.id, 'artifact_type': 'tool_result'},
        )
        self.assertNotIn(self.large_payload, json.dumps(session._get_history()))

        second = self.env['ai.session.artifact'].create({
            'ai_session_id': session.id,
            'artifact_type': 'tool_result',
            'payload': self.mock_text_response('Second payload'),
        })
        # Reverse search order and repeat an ID to check ordering and deduplication together.
        artifact_ids = [second.id, artifact.id, second.id]
        with self.mock_callback_completions([
            self.mock_tool_response(self.hydration_tool, {'artifact_ids': artifact_ids}),
            self.mock_text_response('Hydrated'),
        ]) as transport:
            self._post_user_message_on_session(session, 'Read both artifacts')
        messages = transport.call_args.args[2]['messages']
        self._assert_ephemeral_payload(messages, self.large_payload)
        self._assert_ephemeral_payload(messages, 'Second payload')
        context = '\n'.join(part['text'] for part in messages[-1]['content'] if part['type'] == 'text')
        first_marker, second_marker = (f'artifact_id="{artifact_id}"' for artifact_id in artifact_ids[:2])
        self.assertLess(
            context.index(first_marker), context.index(second_marker),
            'Hydration must preserve the first-occurrence order of requested artifact IDs',
        )
        self.assertEqual(context.count(first_marker), 1, 'Duplicate artifact IDs must share one payload')
        self.assertEqual(
            self.env['ai.session.artifact'].search_count([('ai_session_id', '=', session.id)]),
            2,
            'Hydration must reuse stored artifacts',
        )
        with self.mock_callback_completions([self.mock_text_response('Next')]) as transport:
            self._post_user_message_on_session(session, 'Continue')
        self.assertNotIn(self.large_payload, json.dumps(transport.call_args.args[2]['messages']))
        self.assertNotIn('Second payload', json.dumps(transport.call_args.args[2]['messages']))
        artifacts = self.env['ai.session.artifact'].search([('ai_session_id', '=', session.id)])
        session.unlink()
        self.assertFalse(artifacts.exists())

    def test_payloads_survive_confirmation(self):
        """Reading a payload must not consume it before later tool rounds and confirmation finish."""
        for hydrate in [False, True]:
            with self.subTest(hydrate=hydrate):
                session = self._create_ai_session(self.agent)
                if hydrate:
                    artifact = self.env['ai.session.artifact'].create({
                        'ai_session_id': session.id,
                        'artifact_type': 'tool_result',
                        'payload': self.mock_text_response(self.large_payload),
                    })
                    first_call = self.mock_tool_response(self.hydration_tool, {'artifact_ids': [artifact.id]})
                else:
                    first_call = self.mock_tool_response(self.large_tool)
                with (
                    self.mock_default_tools(self.large_tool | self.confirm_tool),
                    self.mock_callback_completions([
                        first_call,
                        self.mock_tool_response(self.confirm_tool),
                    ]) as before_confirmation,
                ):
                    self._post_user_message_on_session(session, 'Run both tools')
                self.assertEqual(session.loop_state, 'waiting_confirmation')
                self._assert_ephemeral_payload(before_confirmation.call_args.args[2]['messages'], self.large_payload)
                with self.mock_callback_completions([self.mock_text_response('Done')]) as transport:
                    self._confirm_pending_tool(session)
                messages = transport.call_args.args[2]['messages']
                for payload in [self.large_payload, self.confirmed_payload]:
                    self._assert_ephemeral_payload(messages, payload)
                    self.assertNotIn(payload, json.dumps(session._get_history()))
                self.assertEqual(
                    self.env['ai.session.artifact'].search_count([('ai_session_id', '=', session.id)]),
                    2,
                )
                self.assertNotIn('ephemeral_artifact_ids', session.state, 'Completion must release active payloads')

    def test_declined_batch_does_not_replay_completed_payload(self):
        """Declining pending work must release payloads from tools that already completed."""
        session = self._create_ai_session(self.agent)
        with (
            self.mock_default_tools(self.large_tool | self.confirm_tool),
            self.mock_callback_completions([[
                *self.mock_tool_response(self.large_tool), *self.mock_tool_response(self.confirm_tool),
            ]]),
        ):
            self._post_user_message_on_session(session, 'Run both tools')
        with self.mock_callback_completions([]):
            self._resume_pending_tool_on_session(session, {'kind': 'skip'})
        self.assertEqual(session.loop_state, 'ready')
        self.assertEqual(
            self.env['ai.session.artifact'].search_count([('ai_session_id', '=', session.id)]),
            1,
        )
        self.assertNotIn(self.large_payload, json.dumps(session._get_history()))
        with self.mock_callback_completions([self.mock_text_response('Next')]) as transport:
            self._post_user_message_on_session(session, 'Continue')
        self.assertNotIn(self.large_payload, json.dumps(transport.call_args.args[2]['messages']))

    def test_media_context_lifecycle(self):
        """Attached media must remain usable through tool rounds, and retrievable in later exchanges."""
        composer = self.env['ai.composer'].create({
            'name': 'File context', 'interface_key': 'file_viewer_ai_button',
            'focused_model_id': self.env['ir.model']._get_id('ir.attachment'), 'ai_agent_id': self.agent.id,
        })
        for origin in ['composer', 'message']:
            for mimetype, raw, encoded in [('image/png', PNG_RAW, PNG_B64), ('application/pdf', PDF_RAW, PDF_B64)]:
                with self.subTest(origin=origin, mimetype=mimetype):
                    attachment = self.env['ir.attachment'].create({
                        'name': 'report', 'raw': raw, 'mimetype': mimetype, 'description': 'A test caption',
                    })
                    attachment.index_content = 'Quarterly revenue report'
                    if origin == 'composer':
                        result = self.env['ai.agent'].action_launch_ai_chat(
                            composer.interface_key, 'ir.attachment', attachment.id,
                        )
                        session = self.env['ai.session'].search([('channel_id', '=', result['ai_channel_id'])])
                        session.channel_id.name = 'File test'
                    else:
                        session = self._create_ai_session(self.agent)
                    with (
                        self.mock_default_tools(self.small_tool),
                        self.mock_callback_completions([
                            self.mock_tool_response(self.small_tool),
                            self.mock_text_response('Done'),
                        ]) as transport,
                    ):
                        if origin == 'composer':
                            self._post_user_message_on_session(session, 'Describe the file')
                        else:
                            message = session.channel_id.message_post(
                                body='Describe the file', message_type='comment', attachment_ids=[attachment.id],
                            )
                            self._call_ai_endpoint('/ai/start_session_advance', {
                                'channel_id': session.channel_id.id, 'mail_message_id': message.id,
                                'ai_session_config': self._get_ai_session_default_controls(),
                            })
                    for request in transport.call_args_list:
                        self._assert_ephemeral_payload(request.args[2]['messages'], encoded)
                    artifact = self.env['ai.session.artifact'].search([('ai_session_id', '=', session.id)])
                    self.assertEqual(len(artifact), 1)
                    self.assertNotIn('data', artifact.payload)
                    self.assertEqual(artifact.payload['attachment_id'], attachment.id)
                    self.assertIn('report', artifact.preview)
                    self.assertIn('A test caption' if mimetype == 'image/png' else 'Quarterly revenue report', artifact.preview)
                    self.assertNotIn(encoded, json.dumps(session._get_history()))
                    # Hydration depends on the stored source, not the attachment's entry point.
                    if origin == 'composer':
                        continue
                    with (
                        self.mock_default_tools(self.small_tool),
                        self.mock_callback_completions([
                            self.mock_tool_response(self.hydration_tool, {'artifact_ids': [artifact.id]}),
                            self.mock_tool_response(self.small_tool),
                            self.mock_text_response('Hydrated'),
                        ]) as transport,
                    ):
                        self._post_user_message_on_session(session, 'Read the file again')
                    for request in transport.call_args_list[1:]:
                        self._assert_ephemeral_payload(request.args[2]['messages'], encoded)
                    self.assertEqual(
                        self.env['ai.session.artifact'].search_count([('ai_session_id', '=', session.id)]),
                        1,
                    )
                    with self.mock_callback_completions([self.mock_text_response('Next')]) as transport:
                        self._post_user_message_on_session(session, 'Continue')
                    self.assertNotIn(encoded, json.dumps(transport.call_args.args[2]['messages']))

    def test_assistant_media_and_final_tool_result(self):
        """Model replies and tool final replies keep images visible without replaying bytes."""
        for tool_final in [False, True]:
            with self.subTest(tool_final=tool_final):
                session = self._create_ai_session(self.agent)
                attachment = self.env['ir.attachment'].create({
                    'name': 'generated.png', 'raw': PNG_RAW, 'mimetype': 'image/png',
                })
                reply = [{
                    'type': 'inline_data', 'mimetype': 'image/png', 'data': PNG_B64,
                    'metadata': {'attachment_id': attachment.id},
                }]
                if tool_final:
                    def run_tool(record, arguments, tools_context):
                        tools_context['final_message'] = reply
                        return self.large_payload

                    with (
                        patch.object(IrActionsServer, '_ai_tool_run', side_effect=run_tool),
                        self.mock_default_tools(self.large_tool),
                        self.mock_callback_completions([self.mock_tool_response(self.large_tool)]) as transport,
                    ):
                        self._post_user_message_on_session(session, 'Generate an image')
                    self.assertEqual(transport.call_count, 1)
                else:
                    with self.mock_callback_completions([reply]):
                        self._post_user_message_on_session(session, 'Show the image')
                self.assertIn(attachment, session.channel_id.message_ids.attachment_ids)
                self.assertEqual(
                    self.env['ai.session.artifact'].search_count([('ai_session_id', '=', session.id)]),
                    2 if tool_final else 1,
                )
                self.assertEqual(session.event_ids[0].metadata['role'], 'assistant')
                self.assertNotIn(PNG_B64, json.dumps(session._get_history()))
                self.assertNotIn(self.large_payload, json.dumps(session._get_history()))
                with self.mock_callback_completions([self.mock_text_response('Next')]) as transport:
                    self._post_user_message_on_session(session, 'Continue')
                self.assertNotIn(PNG_B64, json.dumps(transport.call_args.args[2]['messages']))
                self.assertNotIn(self.large_payload, json.dumps(transport.call_args.args[2]['messages']))

    def test_artifact_lookup_is_session_scoped(self):
        """Artifact IDs from another session must not grant access, and a session is mandatory."""
        session = self._create_ai_session(self.agent)
        artifact = self.env['ai.session.artifact'].create({
            'ai_session_id': session.id,
            'artifact_type': 'tool_result',
            'payload': self.mock_text_response('First'),
        })
        artifact_ids = [artifact.id]
        self.assertFalse(session._get_artifacts([]))
        other_session = self._create_ai_session(self.agent)
        for owner, requested_ids in [(other_session, artifact_ids), (session, [-1])]:
            with self.subTest(session=owner.id), self.assertRaises(LookupError):
                self.env['ai.tool']._ai_tool_hydrate_artifact({'session_id': owner.id, 'state': {}}, requested_ids)
        with self.assertRaisesRegex(ValueError, 'only be used inside an AI session'):
            self.env['ai.tool']._ai_tool_hydrate_artifact({'state': {}}, artifact_ids)

    def test_hydration_rechecks_source_access(self):
        """Source permissions must be enforced both when requesting and when loading an artifact."""
        user = self.env['res.users'].create({'name': 'Restricted', 'login': 'restricted_artifact'})
        session = self._create_ai_session(self.agent)
        for kind, raw, mimetype in [('image', PNG_RAW, 'image/png'), ('pdf', PDF_RAW, 'application/pdf')]:
            attachment = self.env['ir.attachment'].create({'name': 'private', 'raw': raw, 'mimetype': mimetype})
            sources = [{'attachment_id': attachment.id}]
            if kind == 'image':
                sources.append({'image_path': f'/web/image/ir.attachment/{attachment.id}/raw?unique=test'})
            for source in sources:
                with self.subTest(kind=kind, source=source):
                    artifact = self.env['ai.session.artifact'].create({
                        'ai_session_id': session.id,
                        'artifact_type': kind,
                        'payload': source,
                    })
                    with self.assertRaises(AccessError):
                        self.env['ai.tool'].with_user(user)._ai_tool_hydrate_artifact(
                            {'session_id': session.id, 'state': {}}, [artifact.id],
                        )
                    # Permission can also change after a successful lookup/confirmation.
                    context = {'session_id': session.id, 'state': {}}
                    self.env['ai.tool']._ai_tool_hydrate_artifact(context, [artifact.id])
                    with self.assertRaises(AccessError):
                        artifact.with_user(user).sudo()._get_hydrated_payload()

    def test_media_hydration_preserves_reader_limits_and_missing_sources(self):
        """Hydration must honor media reader limits without modifying sources, and tolerate deleted sources."""
        session = self._create_ai_session(self.agent)
        buffer = io.BytesIO()
        Image.new('RGB', (1920, 1920), color='red').save(buffer, 'PNG')
        image = self.env['ir.attachment'].create({'name': 'large.png', 'raw': buffer.getvalue(), 'mimetype': 'image/png'})
        artifact = self.env['ai.session.artifact'].create({
            'ai_session_id': session.id,
            'artifact_type': 'image',
            'payload': {'attachment_id': image.id},
        })
        hydrated = artifact._get_hydrated_payload()
        self.assertEqual(Image.open(io.BytesIO(base64.b64decode(hydrated[0]['data']))).size, (1024, 1024))
        self.assertEqual(Image.open(io.BytesIO(image.raw.content)).size, (1920, 1920))
        path_artifact = self.env['ai.session.artifact'].create({
            'ai_session_id': session.id,
            'artifact_type': 'image',
            'payload': {'image_path': f'/web/image/ir.attachment/{image.id}/raw'},
        })
        self.assertEqual(path_artifact._get_hydrated_payload()[0]['data'], image.raw.to_base64())

        writer = OdooPdfFileWriter()
        for _ in range(4):
            writer.add_blank_page(width=100, height=100)
        buffer = io.BytesIO()
        writer.write(buffer)
        pdf = self.env['ir.attachment'].create({'name': 'pages.pdf', 'raw': buffer.getvalue(), 'mimetype': 'application/pdf'})
        pdf_artifact = self.env['ai.session.artifact'].create({
            'ai_session_id': session.id,
            'artifact_type': 'pdf',
            'payload': {'attachment_id': pdf.id},
        })
        parts = pdf_artifact.with_context(ai_max_pdf_pages=2)._get_hydrated_payload()
        self.assertEqual(len(OdooPdfFileReader(io.BytesIO(base64.b64decode(parts[0]['data']))).pages), 2)
        (image | pdf).unlink()
        for missing in artifact | path_artifact | pdf_artifact:
            self.assertFalse(missing._get_hydrated_payload())

    def test_storage_threshold_uses_bytes_and_preserves_result_order(self):
        """Only successful, non-hydration results above the UTF-8 byte threshold should be extracted."""
        payload = self.mock_text_response('é' * 80)
        size = len(json.dumps(payload, ensure_ascii=False).encode())
        large = {'tool_name': 'large_tool', 'tool_call_id': 'large', 'success': True, 'result': payload}
        small = {**large, 'tool_call_id': 'small', 'result': self.mock_text_response('small')}
        failed = {**large, 'tool_call_id': 'failed', 'success': False}
        hydration = {**large, 'tool_call_id': 'hydrate', 'tool_name': self.hydration_tool.ai_tool_name}
        outputs = [small, large, failed, hydration]
        for threshold in [0, -1, size, size - 1]:
            with self.subTest(threshold=threshold):
                session = self._create_ai_session(self.agent)
                self.env['ir.config_parameter'].sudo().set_int('ai.tool_result_storage_threshold_bytes', threshold)
                session._store_tool_results(outputs)
                results = session.event_ids[0].metadata['content']
                self.assertEqual([part['tool_call_id'] for part in results], ['small', 'large', 'failed', 'hydrate'])
                for index in [0, 2, 3]:
                    self.assertEqual(results[index], {'type': 'tool_result', **outputs[index]})
                artifacts = self.env['ai.session.artifact'].search([('ai_session_id', '=', session.id)])
                self.assertEqual(len(artifacts), int(0 < threshold < size))
                if artifacts:
                    self.assertEqual(artifacts.payload, payload)
                    self.assertEqual(results[1]['result'][0]['metadata']['artifact_id'], artifacts.id)
                else:
                    self.assertEqual(results[1]['result'], payload)

    def test_preview_and_history_metadata_are_bounded(self):
        """Long names and previews must not turn artifact metadata into large history entries."""
        long_name = 'name' * 2500
        for kind, payload, extra in [
            ('image', {'name': long_name, 'mimetype': 'image/png'}, {'source_part': {'metadata': {'caption': long_name}}}),
            ('pdf', {'name': long_name, 'mimetype': 'application/pdf'}, {}),
            ('tool_result', self.mock_text_response(long_name), {'tool_name': long_name, 'payload_size': 10000}),
        ]:
            with self.subTest(kind=kind):
                preview = get_artifact_preview(self.env, kind, payload, **extra)
                self.assertLessEqual(len(preview), MAX_ARTIFACT_PREVIEW_CHARS)
                self.assertTrue(preview.endswith('...'))
        session = self._create_ai_session(self.agent)
        artifact = self.env['ai.session.artifact'].create({
            'ai_session_id': session.id,
            'artifact_type': 'pdf',
            'payload': {'name': long_name, 'mimetype': 'application/pdf'},
        })
        artifact.preview = long_name
        text = artifact._get_history_text()
        self.assertIn(f'artifact_id: {artifact.id}', text.splitlines())
        self.assertIn('application/pdf', text)
        for line in text.splitlines():
            if line.startswith(('name: ', 'preview: ')):
                self.assertLessEqual(len(line.split(': ', 1)[1]), MAX_ARTIFACT_PREVIEW_CHARS)

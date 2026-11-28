# Part of Odoo. See LICENSE file for full copyright and licensing details.

import json

from odoo import models
from odoo.tools.json import json_default

from odoo.addons.ai.utils.types import AIMessageParts, Message
from odoo.addons.ai_artifact.models.ai_session_artifact import get_artifact_preview


DEFAULT_TOOL_RESULT_STORAGE_THRESHOLD_BYTES = 128 * 1024


class AiSession(models.Model):
    _inherit = 'ai.session'

    def _store_message(self, message: Message) -> Message:
        self.ensure_one()
        history_parts, artifacts = self._extract_message_artifacts(message['content'])
        if message['role'] == 'user':
            self._queue_artifacts(artifacts)
        return super()._store_message({**message, 'content': history_parts})

    def _store_tool_results(self, tool_outputs):
        self.ensure_one()
        tool_outputs, artifacts = self._extract_tool_result_artifacts(tool_outputs)
        self._queue_artifacts(artifacts)
        return super()._store_tool_results(tool_outputs)

    def _get_ephemeral_context(self, state) -> AIMessageParts:
        """Include active artifacts in every model round until this exchange ends.

        :param dict[str, Any] state: Exchange values keyed by name. Alongside the base
            ``context_date`` datetime string and optional ``rag_context`` text,
            ``ephemeral_artifact_ids`` lists active artifact record IDs and
            ``available_tools`` lists server-action IDs, extended with the hydration tool.
        :return: Request-only context, including any queued artifact payloads.
        """
        self.ensure_one()
        parts = super()._get_ephemeral_context(state)
        if artifact_ids := state.get('ephemeral_artifact_ids'):
            artifacts = self._get_artifacts(artifact_ids)
            parts.extend(artifacts._get_ephemeral_parts())
            hydration_tool = self.env.ref('ai_artifact.ir_actions_server_hydrate_artifact')
            state['available_tools'] = list(dict.fromkeys([*state['available_tools'], hydration_tool.id]))
        return parts

    def _finish_exchange(self, status='completed', *, content=None):
        """End artifact availability for this exchange; later exchanges must hydrate them again.

        :param str status: Completion outcome accepted by the base session.
        :param content: Optional response delivered to the user or parent session.
        :rtype: None
        """
        self.ensure_one()
        state = dict(self.state or {})
        state.pop('ephemeral_artifact_ids', None)
        self.state = state
        return super()._finish_exchange(status, content=content)

    def _get_session_default_tools(self):
        self.ensure_one()
        tools = super()._get_session_default_tools()
        if self.env['ai.session.artifact'].sudo().search_count([('ai_session_id', '=', self.id)], limit=1):
            tools |= self.env.ref('ai_artifact.ir_actions_server_hydrate_artifact')
        return tools

    def _queue_artifacts(self, artifacts):
        """Make artifacts available for the rest of this exchange, including after pauses.

        :param artifacts: ``ai.session.artifact`` records belonging to this session.
        :rtype: None
        """
        self.ensure_one()
        if artifacts:
            state = dict(self.state or {})
            state['ephemeral_artifact_ids'] = list(dict.fromkeys([
                *state.get('ephemeral_artifact_ids', []), *artifacts.ids,
            ]))
            self.state = state

    def _get_artifacts(self, artifact_ids):
        """Resolve this session's artifacts in first-occurrence order.

        :param list[int] artifact_ids: Artifact record IDs; duplicates are ignored.
        :return: Matching artifacts with elevated access; source access still needs checking.
        :rtype: ai.session.artifact
        :raises LookupError: An artifact ID is missing or belongs to another session.
        """
        self.ensure_one()
        artifact_ids = list(dict.fromkeys(artifact_ids))
        # sudo: Artifact storage is administrator-only; source permissions are checked separately.
        artifacts = self.env['ai.session.artifact'].sudo().search([
            ('ai_session_id', '=', self.id), ('id', 'in', artifact_ids),
        ])
        if missing := set(artifact_ids) - set(artifacts.ids):
            raise LookupError(f"Stored artifact not found for this AI session: {', '.join(map(str, sorted(missing)))}")
        return artifacts.browse(artifact_ids)

    def _extract_message_artifacts(self, parts):
        """Replace inline images and PDFs with references to their existing sources.

        :param list[dict[str, Any]] parts: Message parts keyed by ``type``. Supported
            ``inline_data`` parts provide ``mimetype`` and ``metadata`` containing an
            ``attachment_id`` or image-only ``image_path``. Other parts remain unchanged.
        :return: History-safe parts and the newly created artifacts, not yet queued.
        :rtype: tuple[list[dict], ai.session.artifact]
        """
        self.ensure_one()
        history_parts = []
        artifacts = self.env['ai.session.artifact'].sudo()
        for part in parts:
            metadata = part.get('metadata') or {}
            mimetype = part.get('mimetype') or ''
            artifact_type = None
            if part['type'] == 'inline_data':
                if mimetype.startswith('image/') and (metadata.get('attachment_id') or metadata.get('image_path')):
                    artifact_type = 'image'
                elif mimetype == 'application/pdf' and metadata.get('attachment_id'):
                    artifact_type = 'pdf'
            if not artifact_type:
                history_parts.append(part)
                continue

            payload = {key: value for key, value in {
                'attachment_id': metadata.get('attachment_id'),
                'image_path': metadata.get('image_path'),
                'aspect_ratio': metadata.get('aspect_ratio'),
                'name': metadata.get('name'),
                'mimetype': mimetype,
            }.items() if value}
            artifact = artifacts.create({
                'ai_session_id': self.id,
                'artifact_type': artifact_type,
                'payload': payload,
                'preview': get_artifact_preview(self.env, artifact_type, payload, source_part=part),
            })
            history_parts.extend(artifact._get_history_parts())
            artifacts |= artifact
        return history_parts, artifacts

    def _extract_tool_result_artifacts(self, tool_results):
        """Replace successful results above the byte threshold with artifact references.

        ``ai.tool_result_storage_threshold_bytes`` controls the UTF-8 JSON size limit
        (128 KiB by default); nonpositive values disable extraction. Failed results,
        hydration responses, and results at or below the limit remain inline.

        :param list[dict[str, Any]] tool_results: Results in execution order, mapping
            ``tool_name`` to the tool's name, ``tool_call_id`` to its originating call,
            ``result`` to message parts, and ``success`` to whether execution succeeded.
        :return: History-safe results and the newly created artifacts, not yet queued.
        :rtype: tuple[list[dict], ai.session.artifact]
        """
        self.ensure_one()
        artifacts = self.env['ai.session.artifact'].sudo()
        threshold = self.env['ir.config_parameter'].sudo().get_int(
            'ai.tool_result_storage_threshold_bytes', DEFAULT_TOOL_RESULT_STORAGE_THRESHOLD_BYTES,
        )
        if threshold <= 0:
            return tool_results, artifacts

        history_results = []
        for result in tool_results:
            if not result.get('success') or result['tool_name'] == 'ai_tool_hydrate_artifact':
                history_results.append(result)
                continue

            size = len(json.dumps(result['result'], default=json_default, ensure_ascii=False).encode())
            if size <= threshold:
                history_results.append(result)
                continue

            artifact = artifacts.create({
                'ai_session_id': self.id,
                'artifact_type': 'tool_result',
                'payload': result['result'],
                'preview': get_artifact_preview(
                    self.env, 'tool_result', result['result'], tool_name=result['tool_name'], payload_size=size,
                ),
            })
            history_results.append({**result, 'result': artifact._get_history_parts()})
            artifacts |= artifact
        return history_results, artifacts

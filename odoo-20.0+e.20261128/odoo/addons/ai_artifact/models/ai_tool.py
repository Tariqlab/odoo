# Part of Odoo. See LICENSE file for full copyright and licensing details.

from odoo import models


class AITool(models.AbstractModel):
    _inherit = 'ai.tool'

    def _ai_tool_hydrate_artifact(self, tool_context: dict, artifact_ids: list[int]) -> dict:
        """Make stored payloads available for the remainder of the current exchange.

        Artifact record IDs are not a security boundary: lookup is always scoped
        to the session currently running the tool call.
        Check source access now, but leave binary reads to request construction.

        :param dict tool_context: Active session's tool context, including mutable exchange state.
        :param list[int] artifact_ids: Artifact record IDs belonging to that session.
        :return: Retrieval acknowledgement and a user-facing summary, without the payloads.
        :rtype: dict
        :raises ValueError: No active session was supplied.
        :raises LookupError: An artifact ID is missing or belongs to another session.
        :raises AccessError: The requesting user cannot read an artifact's source.
        """
        ai_session_id = tool_context.get('session_id')
        if not ai_session_id:
            raise ValueError("The artifact hydration tool can only be used inside an AI session.")

        artifacts = self.env['ai.session'].sudo().browse(ai_session_id)._get_artifacts(artifact_ids)
        artifacts._check_source_access()
        tool_context['state'].setdefault('ephemeral_artifact_ids', []).extend(artifacts.ids)
        return {
            'response': '\n'.join([
                "Loaded. Use the requested contents in this request's <odoo_ephemeral_artifacts> block.",
                *[f'- artifact_id: {artifact.id} ({artifact.artifact_type})' for artifact in artifacts],
            ]),
            'summary': {'text': self.env._("Retrieved stored content")},
        }

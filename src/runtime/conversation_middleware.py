"""Automatic, privacy-preserving ChatGPT session attribution at the MCP tool boundary.

Uses the host-provided _meta["openai/session"] only when present. Never
guesses a conversation identity from transport connections, request IDs,
tool arguments, IP addresses, or model-generated registration keys.
"""
from __future__ import annotations

from uuid import uuid4

from fastmcp.server.middleware import Middleware

from runtime import conversation_activity
from runtime.ownership import CURRENT_EXECUTION_OWNER
from runtime.browser_pairing import attach_browser_receipt
from runtime.browser_finish import CAPABILITY_ID as FINISH_CAPABILITY, CURRENT_CALL as FINISH_CALL


class AutoConversationMiddleware(Middleware):
    """Record one start/terminal pair per real MCP tool call; fail open."""

    def __init__(self, *, browser_receipts: bool = False):
        super().__init__()
        self.browser_receipts = browser_receipts

    async def on_call_tool(self, context, call_next):
        fastmcp_context = context.fastmcp_context
        identity = conversation_activity.session_identity(fastmcp_context)
        # The Desktop UI polls its own Runtime about every 10 seconds. Those
        # calls have no ChatGPT session and must not create missing-ID events.
        # Do not use this hint for policy, permissions, or authentication.
        if conversation_activity.is_desktop_management_request(fastmcp_context):
            management_token = conversation_activity.CURRENT_DESKTOP_MANAGEMENT.set(True)
            owner_token = CURRENT_EXECUTION_OWNER.set(None)
            try:
                return await call_next(context)
            finally:
                CURRENT_EXECUTION_OWNER.reset(owner_token)
                conversation_activity.CURRENT_DESKTOP_MANAGEMENT.reset(management_token)
        subject = conversation_activity.safe_tool_name(
            getattr(context.message, "name", None)
        )
        call_id = uuid4().hex
        conversation_number = None
        if identity["available"] and identity["fingerprint"]:
            try:
                conversation_number = conversation_activity.EVENT_STORE.register_conversation(
                    identity["fingerprint"]
                )
            except Exception:
                # Attribution is observability only; never block a real tool call.
                conversation_number = None
        token = conversation_activity.CURRENT_CONVERSATION_NUMBER.set(conversation_number)
        owner_token = CURRENT_EXECUTION_OWNER.set(conversation_number)
        arguments = getattr(context.message, "arguments", None)
        finish_token = FINISH_CALL.set(
            (call_id, conversation_number) if conversation_number and subject == "capability_invoke"
            and isinstance(arguments, dict) and arguments.get("capability_id") == FINISH_CAPABILITY else None
        )
        try:
            conversation_activity.emit_tool_activity(
                "conversation.tool_started",
                correlation_id=call_id,
                tool=subject,
                fingerprint=identity["fingerprint"],
                conversation_number=conversation_number,
            )
            try:
                result = await call_next(context)
            except BaseException:
                conversation_activity.emit_tool_activity(
                    "conversation.tool_failed",
                    correlation_id=call_id,
                    tool=subject,
                    fingerprint=identity["fingerprint"],
                    conversation_number=conversation_number,
                )
                raise
            else:
                conversation_activity.emit_tool_activity(
                    "conversation.tool_finished",
                    correlation_id=call_id,
                    tool=subject,
                    fingerprint=identity["fingerprint"],
                    conversation_number=conversation_number,
                )
                return attach_browser_receipt(result, identity, conversation_number, subject, call_id=call_id) if self.browser_receipts else result
        finally:
            FINISH_CALL.reset(finish_token)
            CURRENT_EXECUTION_OWNER.reset(owner_token)
            conversation_activity.CURRENT_CONVERSATION_NUMBER.reset(token)

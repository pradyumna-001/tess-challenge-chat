"""Complete audit taxonomy + flow reconstruction (issue #14, ADR 014).

The taxonomy below mirrors CLAUDE.md §6.6. Event rows are normalized
at construction (see ``AuditEvent.__init__``): non-empty
``correlation_id``, sanitized payloads, derived ``error_code``. This
module adds the read side: given the events of one conversation,
reconstruct the complete flow — messages, tool calls, credits,
compactions, shares — and flag dangling lifecycles (a started tool
with no terminal event, a reserved credit never settled, a message
sent with no completion).
"""

from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any, Iterable

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import AuditEvent

# CLAUDE.md §6.6 minimum taxonomy (issue #14 title says 17; the list
# itself carries 18 names including deploy_health_checked), plus the
# four memory events added by issue #69 (ADR 046) and the
# rate-limit event added by issue #102.
AUDIT_TAXONOMY: tuple[str, ...] = (
    "conversation_created",
    "message_sent",
    "message_completed",
    "tool_call_started",
    "tool_call_succeeded",
    "tool_call_failed",
    "document_ingested",
    "image_analyzed",
    "compaction_started",
    "compaction_completed",
    "credit_reserved",
    "credit_settled",
    "credit_cap_reached",
    "share_created",
    "share_viewed",
    "share_revoked",
    "auth_login",
    "deploy_health_checked",
    "memory_created",
    "memory_superseded",
    "memory_deleted",
    "memory_extraction_discarded",
    "rate_limit_exceeded",
)

_TOOL_TERMINAL = {"tool_call_succeeded", "tool_call_failed", "tool_call_denied"}


def record_audit_event(
    db: AsyncSession,
    event_name: str,
    *,
    user_id: str | None = None,
    conversation_id: str | None = None,
    correlation_id: str | None = None,
    status: str = "succeeded",
    model: str | None = None,
    tool_name: str | None = None,
    tokens_used: int | None = None,
    cost_cents: int | None = None,
    latency_ms: int | None = None,
    error_message: str | None = None,
    error_code: str | None = None,
    event_metadata: dict[str, Any] | None = None,
) -> AuditEvent:
    """Append one normalized audit event (caller commits)."""
    event = AuditEvent(
        event_name=event_name,
        user_id=user_id,
        conversation_id=conversation_id,
        correlation_id=correlation_id,
        status=status,
        model=model,
        tool_name=tool_name,
        tokens_used=tokens_used,
        cost_cents=cost_cents,
        latency_ms=latency_ms,
        error_message=error_message,
        error_code=error_code,
        event_metadata=event_metadata,
    )
    db.add(event)
    return event


def _metadata(event: AuditEvent) -> dict[str, Any]:
    return event.event_metadata if isinstance(event.event_metadata, dict) else {}


def _summary(event: AuditEvent) -> str:
    meta = _metadata(event)
    name = event.event_name
    if name == "conversation_created":
        return "Conversa criada"
    if name == "message_sent":
        return "Mensagem do usuário registrada"
    if name == "message_completed":
        return "Resposta concluída" if event.status == "succeeded" else "Resposta falhou"
    if name == "tool_call_started":
        return f"Ferramenta {event.tool_name or 'desconhecida'} iniciada"
    if name in _TOOL_TERMINAL:
        verb = (
            "concluída"
            if name == "tool_call_succeeded"
            else "negada por permissão"
            if name == "tool_call_denied"
            else "falhou"
        )
        return f"Ferramenta {event.tool_name or 'desconhecida'} {verb}"
    if name == "document_ingested":
        return "Documento ingerido" if event.status == "succeeded" else "Ingestão de documento falhou"
    if name == "image_analyzed":
        return "Imagem analisada" if event.status == "succeeded" else "Análise de imagem falhou"
    if name == "compaction_started":
        return "Compactação iniciada"
    if name == "compaction_completed":
        return "Compactação concluída" if event.status == "succeeded" else "Compactação falhou"
    if name == "credit_reserved":
        return "Créditos reservados"
    if name == "credit_settled":
        return "Créditos liquidados" if event.status == "succeeded" else "Liquidação de créditos falhou"
    if name == "credit_cap_reached":
        return "Limite de créditos atingido"
    if name == "share_created":
        return "Link de compartilhamento criado"
    if name == "share_viewed":
        return "Link compartilhado visualizado" if event.status == "succeeded" else "Visualização de link negada"
    if name == "share_revoked":
        return "Link de compartilhamento revogado"
    if name == "auth_login":
        return "Login registrado" if event.status == "succeeded" else "Login falhou"
    if name == "deploy_health_checked":
        return "Deploy verificado"
    if name == "rate_limit_exceeded":
        return "Limite de requisições atingido"
    if name == "memory_created":
        return "Memória registrada"
    if name == "memory_superseded":
        return "Memória substituída por fato mais recente"
    if name == "memory_deleted":
        return "Memória apagada pelo usuário"
    if name == "memory_extraction_discarded":
        return "Candidato de memória descartado"
    if meta.get("turn_key"):
        return f"Evento {name} do turno"
    return f"Evento {name}"


def reconstruct_flow(events: Iterable[AuditEvent]) -> dict[str, Any]:
    """Reconstruct one conversation's flow from its audit events alone.

    Events are expected in chronological order (the audit endpoint
    orders by ``created_at``). The result is JSON-serializable and
    carries no message content: ids, counts, tools, costs and
    sanitized source URLs only.
    """
    ordered = list(events)
    steps: list[dict[str, Any]] = []
    by_correlation: dict[str, list[AuditEvent]] = defaultdict(list)
    sources: list[dict[str, str]] = []
    seen_sources: set[str] = set()

    for seq, event in enumerate(ordered, start=1):
        meta = _metadata(event)
        by_correlation[event.correlation_id].append(event)
        for source in meta.get("sources") or []:
            if isinstance(source, dict) and source.get("url"):
                url = str(source["url"])
                if url not in seen_sources:
                    seen_sources.add(url)
                    sources.append(
                        {"title": str(source.get("title") or url), "url": url}
                    )
        steps.append(
            {
                "seq": seq,
                "event_name": event.event_name,
                "status": event.status,
                "summary": _summary(event),
                "correlation_id": event.correlation_id,
                "tool_name": event.tool_name,
                "model": event.model,
                "tokens_used": event.tokens_used,
                "cost_cents": event.cost_cents,
                "latency_ms": event.latency_ms,
                "error_code": event.error_code,
                "message_id": meta.get("message_id"),
                "tool_call_id": meta.get("tool_call_id"),
                "document_id": meta.get("document_id"),
                "share_id": meta.get("share_id"),
                "created_at": event.created_at.isoformat()
                if event.created_at
                else None,
            }
        )

    correlations: list[dict[str, Any]] = []
    dangling: list[str] = []
    for correlation_id, group in by_correlation.items():
        names = [e.event_name for e in group]
        tool_started = [e for e in group if e.event_name == "tool_call_started"]
        tool_terminal = [e for e in group if e.event_name in _TOOL_TERMINAL]
        compaction_started = names.count("compaction_started")
        compaction_completed = names.count("compaction_completed")
        reserved = names.count("credit_reserved")
        settled = names.count("credit_settled")
        checks = {
            "message_completed": (
                "message_completed" in names if "message_sent" in names else None
            ),
            "tools_paired": len(tool_terminal) >= len(tool_started),
            "compaction_paired": compaction_completed >= compaction_started,
            "credits_settled": settled >= reserved,
        }
        if checks["message_completed"] is False:
            dangling.append(f"{correlation_id}: message_sent without message_completed")
        if not checks["tools_paired"]:
            dangling.append(f"{correlation_id}: tool_call_started without terminal event")
        if not checks["compaction_paired"]:
            dangling.append(f"{correlation_id}: compaction_started without compaction_completed")
        if not checks["credits_settled"]:
            dangling.append(f"{correlation_id}: credit_reserved without credit_settled")
        correlations.append(
            {
                "correlation_id": correlation_id,
                "events": names,
                "checks": checks,
                "complete": all(v is not False for v in checks.values()),
            }
        )

    counts = Counter(e.event_name for e in ordered)
    total_tokens = sum(
        e.tokens_used or 0 for e in ordered if e.event_name == "message_completed"
    )
    total_cost = sum(
        e.cost_cents or 0 for e in ordered if e.event_name == "credit_settled"
    )
    taxonomy_present = [name for name in AUDIT_TAXONOMY if counts.get(name)]
    return {
        "event_count": len(ordered),
        "complete": bool(ordered) and not dangling,
        "dangling": dangling,
        "counts": dict(counts),
        "taxonomy_present": taxonomy_present,
        "taxonomy_missing": [n for n in AUDIT_TAXONOMY if not counts.get(n)],
        "total_tokens": total_tokens,
        "total_cost_cents": total_cost,
        "sources": sources,
        "correlations": correlations,
        "steps": steps,
    }

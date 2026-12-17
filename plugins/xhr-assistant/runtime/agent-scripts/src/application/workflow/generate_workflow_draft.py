from __future__ import annotations

from collections import Counter
import json
import re
import unicodedata
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from src.core.interfaces.http_client import HttpClient
from src.core.models.request_context import RequestContext
from src.shared.result import error_result, ok_result
from src.shared.progress import emit_progress
from src.shared.http import request_json
from src.application.workflow import list_approver_groups
from src.application.workflow.request_comparisons import (
    OPPOSITE_OPERATOR,
    SYMBOLIC_COMPARISON,
    UNNAMED_FIELDS,
    complement,
    complementary_clauses,
    requested_comparisons,
    stated_in,
    symbolic,
)

_APPROVAL_PLAN_REPAIR_HINT = ("Repair the compact plan, do not switch to handwritten steps. "
                "args.approval_plan_json must be {condition:'${<exact comparison>}',"
                "approvals:[{label:<level label>,actor:<exact actor key>}],otherwise:'AUTO_APPROVE'} when the "
                "condition leads to the approvals, or {condition:'${<exact comparison>}',then:'AUTO_APPROVE',"
                "approvals:[...]} when the condition leads to automatic approval and the approvals apply otherwise. "
                "Keep the user's condition as stated; never negate it to fit a shape. "
                "When the user states no condition, send only {approvals:[...]} and never invent one. "
                "Put ALL ordered levels inside this approvals array, never args.approvals. "
                "Use singular actor. Omit steps_json and trigger_json.")

_ON_REMINDER_TIME = (r"\b(?:on|at)\s+(?:(?:the|that|its)\s+)?"
                     r"(?:(?:document|contract)\s+)?"
                     r"(?:date|day|expiry|expiration|due date|effective date)\b")


TASK_GROUPS = {
    "APPROVAL_TASK": "APPROVAL_TASK",
    "AUTO_APPROVAL_TASK": "APPROVAL_TASK",
    "AUTO_REJECTION_TASK": "APPROVAL_TASK",
    "ACKNOWLEDGE_POLICY_TASK": "ACTION_TASK",
    "UPLOAD_DOCUMENT_TASK": "ACTION_TASK",
    "FILL_FORM_TASK": "ACTION_TASK",
    "ONBOARDING_FILL_FORM_TASK": "ACTION_TASK",
    "UPDATE_EMPLOYEE_CONTACT_TASK": "ACTION_TASK",
    "UPDATE_EMPLOYEE_EMERGENCY_CONTACT_TASK": "ACTION_TASK",
    "TASK_LIST_ASSIGNMENT_TASK": "ACTION_TASK",
    "EMAIL_NOTIFICATION_TASK": "SYSTEM_TASK",
    "IN_APP_NOTIFICATION_TASK": "SYSTEM_TASK",
}


def _clarification_result(
    error: str, topic: str, hint: str | None = None, *, resolve_first: bool = True,
) -> dict[str, Any]:
    """Signal a missing user choice without drafting a language-specific reply."""
    data = {"next_step": "resolve_or_clarify" if resolve_first else "clarify_user",
            "clarification_topic": topic}
    if hint:
        data["hint"] = hint
    return {**error_result(error), **({"hint": hint} if hint else {}), "data": data}


def _context_data(context: RequestContext) -> dict[str, Any]:
    raw = context.request_headers.get("x-agent-client-context-data")
    if not isinstance(raw, str):
        return {}
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _context_events(context: RequestContext) -> list[dict[str, Any]]:
    data = _context_data(context)
    options = data.get("workflow_options") if isinstance(data, dict) else None
    events = options.get("events") if isinstance(options, dict) else None
    return [event for event in events if isinstance(event, dict)] if isinstance(events, list) else []


def _wire_keys(value: Any) -> Any:
    """Match the platform FE request key conversion for WES JSON bodies."""
    if isinstance(value, list):
        return [_wire_keys(item) for item in value]
    if isinstance(value, dict):
        return {
            (key if "." in key else re.sub(r"([A-Z])", r"_\1", key).lower()): _wire_keys(item)
            for key, item in value.items()
        }
    return value


async def _validate_approval_actors(
    steps: list[dict[str, Any]], context: RequestContext, http_client: HttpClient | None,
    request_text: str | None = None, original_request_text: str | None = None,
) -> str | None:
    actor_tasks = [
        task for step in steps if step.get("type") == "STEP"
        for task in step.get("tasks", []) if isinstance(task, dict)
        and task.get("type") in {"APPROVAL_TASK", "EMAIL_NOTIFICATION_TASK", "IN_APP_NOTIFICATION_TASK"}
    ]
    selected_roles: set[str] = set()
    notification_tasks = [task for task in actor_tasks if task.get("type") in {
        "EMAIL_NOTIFICATION_TASK", "IN_APP_NOTIFICATION_TASK",
    }]
    for task in actor_tasks:
        if "approverGroupName" in task:
            return "workflow_approver_group_invalid"
        actors = task.get("actors", [])
        if not isinstance(actors, list) or any(not isinstance(actor, str) for actor in actors):
            return "workflow_approver_actor_invalid"
        for actor in actors:
            if actor == "ROLE(DIRECT_LINE_MANAGER)" or _is_uuid(actor):
                continue
            if not re.fullmatch(r"ROLE\([A-Z][A-Z0-9_]*\)", actor):
                return "workflow_approver_actor_invalid"
            selected_roles.add(actor)
    if notification_tasks and not original_request_text:
        return "workflow_reminder_recipient_unrequested"
    approval_tasks = [task for task in actor_tasks if task.get("type") == "APPROVAL_TASK"]
    if selected_roles or notification_tasks or (approval_tasks and original_request_text):
        result = await list_approver_groups.run({}, context, http_client)
        if not result.get("ok"):
            return result.get("error", "workflow_approver_groups_unavailable")
        groups = result["data"]["groups"]
        available = {group["actor_key"] for group in groups}
        if not selected_roles <= available:
            return "workflow_approver_group_missing_or_ambiguous"
        by_key = {group["actor_key"]: group.get("name", "") for group in groups}
        by_key["ROLE(DIRECT_LINE_MANAGER)"] = "Direct Line Manager"
        def confirmed_single_recipient_source(name: str) -> str | None:
            latest = (original_request_text or "").rsplit("\n\n", 1)[-1].strip(" .!\n\t")
            if (not name or len(notification_tasks) != 1
                    or context.request_headers.get("x-agent-workflow-continuation") != "true"):
                return None
            if _bare_recipient_answer(latest, name):
                return original_request_text
            # A recipient answer may also explicitly replace one reminder's
            # timing. Validate against that human correction, never against a
            # model translation or an invented default. Multiple timings or
            # recipient choices remain ambiguous and cannot use this shortcut.
            correction = re.match(re.escape(name) + r"\.\s*(?:change|update|revise)\s+"
                                  r"(?:the\s+)?reminder\s+to\s+", latest, re.I)
            prior, separator, _ = (original_request_text or "").rpartition("\n\n")
            timing_pattern = r"\b\d+\s+(?:day|week|month)s?\s+(?:before|after)\b"
            old_times = list(re.finditer(timing_pattern, prior, re.I))
            new_times = list(re.finditer(timing_pattern, latest, re.I))
            if (not correction or not separator or len(old_times) != 1 or len(new_times) != 1
                    or new_times[0].start() != correction.end()
                    or re.search(r"\b(?:not|never|without|except|don't)\b", latest, re.I)
                    or any(other != name and other and other.casefold() not in name.casefold() and re.search(
                        r"(?<!\w)" + re.escape(other) + r"(?!\w)", latest, re.I)
                        for other in by_key.values())):
                return None
            old = old_times[0]
            return prior[:old.start()] + new_times[0].group() + prior[old.end():]
        if approval_tasks and original_request_text:
            folded_request = "".join(char for char in unicodedata.normalize("NFD", original_request_text.casefold())
                                     if not unicodedata.combining(char)).replace("\u0111", "d")
            explicit_sequence = bool(re.search(r"\b(?:sequential(?:ly)?|in order|lan luot)\b", folded_request))
            # Exact live catalog names in authenticated wording are stronger
            # evidence than model-authored labels/English intent. Prefer longest
            # spans so Department Lead does not match inside Deputy Department Lead.
            mentions = [(match.start(), match.end(), key) for key, name in by_key.items() if name
                        for match in re.finditer(r"(?<!\w)" + re.escape(name) + r"(?!\w)",
                                                 original_request_text, re.I)]
            # Common approval-chain shorthand is evidence only in an explicitly
            # sequential request. Never infer a department from an arbitrary
            # substring or allow an ambiguous catalog prefix to choose a group.
            if explicit_sequence:
                for alias in ("manager", "hr", "finance"):
                    for match in re.finditer(r"(?<!\w)" + alias + r"(?!\w)", original_request_text, re.I):
                        if any(match.start() >= start and match.end() <= end for start, end, _ in mentions):
                            continue
                        candidates = ({"ROLE(DIRECT_LINE_MANAGER)"} if alias == "manager" else {
                            key for key, name in by_key.items()
                            if re.match(re.escape(alias) + r"\b", name, re.I)})
                        if len(candidates) != 1 or (alias != "manager" and not any(
                            by_key[key].casefold() == alias + " manager" for key in candidates)):
                            return "workflow_approver_group_missing_or_ambiguous"
                        mentions.append((match.start(), match.end(), next(iter(candidates))))
            selected_mentions = []
            for mention in sorted(mentions, key=lambda item: item[1] - item[0], reverse=True):
                if not any(mention[0] >= prior[0] and mention[1] <= prior[1] for prior in selected_mentions):
                    selected_mentions.append(mention)
            selected_mentions.sort()
            ordered = [key for _, _, key in selected_mentions]
            plain_named_list = all(re.fullmatch(r"\s*(?:[,;]|->|\u2192)?\s*(?:(?:then|and)\s+)?",
                original_request_text[left[1]:right[0]], re.I)
                for left, right in zip(selected_mentions, selected_mentions[1:]))
            exact_named_sequence = (explicit_sequence and plain_named_list and len(ordered) >= 2
                                    and len(set(ordered)) == len(ordered))
            nodes = {step["id"]: step for step in steps if step.get("type") == "STEP"
                     and len(step.get("tasks", [])) == 1 and step["tasks"][0] in approval_tasks}
            roots = set(nodes) - {node.get("targetStepId") for node in nodes.values()}
            chain, visited = [], set()
            node_id = next(iter(roots)) if len(roots) == 1 else None
            while node_id in nodes and node_id not in visited:
                visited.add(node_id)
                chain.extend(nodes[node_id]["tasks"][0].get("actors", []))
                node_id = nodes[node_id].get("targetStepId")
            if exact_named_sequence:
                # A malformed graph must not bypass the order check simply by
                # adding, dropping or merging approval levels.
                if not (len(ordered) == len(approval_tasks) == len(chain) == len(visited)) or chain != ordered:
                    return "workflow_approver_group_request_mismatch"
            elif len(ordered) == len(approval_tasks) == len(chain) == len(visited):
                if chain != ordered:
                    return "workflow_approver_group_request_mismatch"
        missing = [(step, task) for step in steps for task in step.get("tasks", [])
                   if task in notification_tasks and not task.get("actors")]
        if missing:
            # A model omission is repairable when the human already made one
            # exact, positive choice for this time/channel. Do not populate the
            # actors automatically or ask the human to repeat that choice.
            for step, task in missing:
                named = [name for name in by_key.values() if name
                         and (confirmed_single_recipient_source(name) or (
                             not _recipient_negated_in_original(original_request_text, name)
                             and _notification_assignment_supported(original_request_text, name,
                                 step.get("triggerTiming"), task["type"])))]
                if len(named) != 1:
                    return "workflow_reminder_recipient_unrequested"
            return "workflow_reminder_intent_mismatch"
        for step in steps:
            if step.get("type") != "STEP":
                continue
            timing = step.get("triggerTiming")
            for task in step.get("tasks", []):
                if not isinstance(task, dict):
                    continue
                if task.get("type") not in {"EMAIL_NOTIFICATION_TASK", "IN_APP_NOTIFICATION_TASK"}:
                    continue
                for actor in task.get("actors", []):
                    name = by_key.get(actor)
                    # The English intent is model-authored. A translated
                    # restatement must not introduce a recipient absent
                    # from the user's original request, even on Home where
                    # no Workflow client context was supplied.
                    if not name or not re.search(
                        r"(?<!\w)" + re.escape(name.casefold()) + r"(?!\w)",
                        original_request_text.casefold(),
                    ):
                        return "workflow_reminder_recipient_unrequested"
                    # An English model restatement must not turn a negated
                    # recipient in the authenticated wording into a positive one.
                    confirmed = confirmed_single_recipient_source(name)
                    latest_answer = (original_request_text or "").rsplit("\n\n", 1)[-1].strip(" .!\n\t")
                    if (not confirmed and re.match(re.escape(name) + r"\.\s*(?:change|update|revise)\s+"
                                                   r"(?:the\s+)?reminder\s+to\s+", latest_answer, re.I)):
                        return "workflow_reminder_recipient_unrequested"
                    if confirmed and not _reminder_request_matches_steps(confirmed, steps):
                        return "workflow_reminder_source_mismatch"
                    if not confirmed and _recipient_negated_in_original(original_request_text, name):
                        return "workflow_reminder_recipient_unrequested"
                    # Preserve an already explicit time/channel binding from
                    # the human wording. Mentioning HR for reminder one does
                    # not authorize the model to assign HR to reminder two.
                    original_timings = [s.get("triggerTiming") for s in steps if s.get("type") == "STEP"]
                    if (any(_timed_recipient_evidence(original_request_text, name, value)
                            for value in original_timings)
                            and not _notification_assignment_supported(
                                original_request_text, name, timing, task["type"])):
                        return "workflow_reminder_recipient_unrequested"
                    single_confirmed_intent = bool(confirmed and request_text
                        and _explicit_recipient(request_text, name)
                        and _reminder_request_matches_steps(request_text, steps))
                    if request_text and not single_confirmed_intent and (not _explicit_recipient(request_text, name)
                            or (timing is not None and not _notification_assignment_supported(
                                request_text, name, timing, task["type"],
                            ))):
                        if confirmed or (timing is not None and _notification_assignment_supported(
                                original_request_text, name, timing, task["type"])):
                            return "workflow_reminder_intent_mismatch"
                        return "workflow_reminder_recipient_unrequested"
        if request_text:
            for task in actor_tasks:
                for actor in task.get("actors", []):
                    name = by_key.get(actor)
                    if name and re.search(r"\b(?:deputy|assistant)\b", name, re.IGNORECASE) \
                            and not _explicit_senior_substitute(request_text, name):
                        return "workflow_approver_group_request_mismatch"
    return None


def _recipient_negated_in_original(request_text: str, name: str) -> bool:
    def folded(text: str) -> str:
        text = text.casefold().replace("\u0111\u1eebng", "never")
        return "".join(char for char in unicodedata.normalize("NFD", text)
                       if not unicodedata.combining(char)).replace("\u0111", "d")

    name_pattern = r"(?<!\w)" + re.escape(folded(name)) + r"(?!\w)"
    for clause in _role_clauses(folded(request_text)):
        if re.search(name_pattern, clause) and re.search(
            r"\b(?:not|never|without|except|avoid|khong)\b"
            r"|\b(?:don|doesn|shouldn|mustn|won)['\u2019]?t\b"
            r"|\bdung\s+(?:gui|nhac|thong bao)\b", clause,
        ):
            return True
    return False


_RECIPIENT_ANSWER_FILLER = frozenset((
    "to the send it them reminder recipient group is should be use please ok okay yes "
    "gui cho nhom nguoi nhan la dung chon vang da nhe a"
).split())


def _bare_recipient_answer(answer: str, name: str) -> bool:
    """True when a reply names exactly this group plus only connective words.

    "HR Manager", "gửi cho HR Manager" and "Send it to the HR Manager group"
    qualify; replies with another word ("maybe", "or Finance Manager") do not.
    """
    def fold(text: str) -> str:
        return "".join(char for char in unicodedata.normalize("NFD", text.casefold())
                       if not unicodedata.combining(char)).replace("đ", "d")

    folded = fold(answer)
    pattern = r"(?<!\w)" + re.escape(fold(name)) + r"(?!\w)"
    if not name or len(re.findall(pattern, folded)) != 1:
        return False
    remainder = re.findall(r"[^\W\d_]+", re.sub(pattern, " ", folded))
    return all(word in _RECIPIENT_ANSWER_FILLER for word in remainder)


def _requested_step_evidence(request_text: str, event: dict[str, Any]) -> bool:
    for label in (event.get("eventName"), event.get("eventKey")):
        if isinstance(label, str) and label:
            request_text = re.sub(re.escape(label), " ", request_text, flags=re.IGNORECASE)
    folded = "".join(char for char in unicodedata.normalize("NFD", request_text.casefold())
                     if not unicodedata.combining(char)).replace("\u0111", "d")
    if re.search(
        r"\b(?:approv\w*|reject\w*|review|email|e-mail|notif\w*|remind\w*|"
        r"duyet|nhac|gui|thong bao|upload|acknowledge|fill form|assign\w*|gan)\b", folded):
        return True
    # Reject recognized setup-only wording after removing the event label.
    # Unknown wording/languages retain the existing translation/graph checks;
    # an English/Vietnamese verb list must not become a language allowlist.
    setup_words = set((
        "a an the please for from when create build make generate configure setup help new draft set up workflow workflows ask me which what event events "
        "and steps step to use i want can you only just without saving save inactive open "
        "tao luong quy trinh cho su kien hoi toi nao va cac buoc dung hay giup minh nhap ban khong luu"
    ).split())
    for label in (event.get("eventName"), event.get("eventKey")):
        if isinstance(label, str):
            setup_words.update(re.findall(r"[^\W\d_]+", label.casefold()))
    if str(event.get("eventKey", "")).startswith("time_off."):
        setup_words.add("timeoff")
    return any(token not in setup_words for token in re.findall(r"[^\W\d_]+|\d+", folded))


def _explicit_recipient(request_text: str, name: str) -> bool:
    """Require a positive recipient clause, not an incidental or negated mention."""
    clauses = _role_clauses(request_text)
    matching = [clause for clause in clauses if re.search(
        r"(?<!\w)" + re.escape(name.casefold()) + r"(?!\w)", clause,
    )]
    if any(re.search(r"\b(?:not|never|without|except|avoid|instead)\b", clause) for clause in matching):
        return False
    for clause in matching:
        if re.search(r"\b(?:approval|approve|approver|assign)\b", clause):
            if not re.search(
                r"\bassign\s+(?:the\s+)?" + re.escape(name.casefold())
                + r"(?:\s+group)?\s+(?:to|for)\s+(?:both|all)\s+reminders?\b", clause,
            ):
                continue
        match = re.search(r"(?<!\w)" + re.escape(name.casefold()) + r"(?!\w)", clause)
        prefix = clause[:match.start()]
        if re.search(r"\b(?:use|assign)\s+(?:the\s+)?$", prefix) and re.search(
            r"^\s*(?:group\s+)?(?:to|for)\s+(?:both|all)\s+reminders?\b",
            clause[match.end():],
        ):
            return True
        if re.search(r"\b(?:to|email|notify|remind|recipient|recipients)\s+(?:the\s+)?$", prefix):
            return True
        if re.search(r"^\s+(?:receive|receives|should receive|will receive)\b", clause[match.end():]):
            return True
    return False


def _explicit_senior_substitute(request_text: str, name: str) -> bool:
    matching = [clause for clause in _role_clauses(request_text) if re.search(
        r"(?<!\w)" + re.escape(name.casefold()) + r"(?!\w)", clause,
    )]
    return bool(matching) and not any(
        re.search(r"\b(?:not|never|without|except|avoid|instead)\b", clause)
        for clause in matching
    ) and any(re.search(
        re.escape(name.casefold()) + r"\s+(?:approval|approves|should approve|will approve|is approver)\b"
        r"|\b(?:approval|approve|approver)\s+(?:by|from|to)\s+" + re.escape(name.casefold()) + r"\b",
        clause,
    ) for clause in matching)


def _role_clauses(request_text: str) -> list[str]:
    return re.split(r"[,.;!?]|\b(?:but|then|and)\b", request_text.casefold())


def _timed_recipient_evidence(request_text: str, name: str, timing: Any) -> bool:
    if not isinstance(timing, dict) or timing.get("operator") not in {"BEFORE", "AFTER", "ON"}:
        return False
    if timing["operator"] == "ON":
        pattern = _ON_REMINDER_TIME
    else:
        value, unit = timing.get("value"), str(timing.get("unit") or "").lower()
        if type(value) is not int or unit not in {"days", "weeks", "months"}:
            return False
        singular = unit[:-1]
        amount = str(value)
        for word, number in _APPROVAL_COUNT_WORDS.items():
            if number == value:
                amount += "|" + word
        pattern = rf"\b(?:{amount})\s+{singular}s?\s+{timing['operator'].lower()}\b"
    for clause in re.split(r"[,.;!?]|\bthen\b|\band\b", request_text.casefold()):
        if re.search(r"(?<!\w)" + re.escape(name.casefold()) + r"(?!\w)", clause) \
                and re.search(pattern, clause) \
                and not re.search(r"\b(?:not|never|without|except|avoid|instead)\b", clause):
            return True
    return False


def _notification_assignment_supported(
    request_text: str, name: str, timing: Any, task_type: str,
) -> bool:
    lower = request_text.casefold()
    global_recipient = re.search(
        r"\b(?:both|all)\s+reminders?\s+to\s+(?:the\s+)?" + re.escape(name.casefold()) + r"\b"
        r"|\b(?:use|assign)\s+(?:the\s+)?" + re.escape(name.casefold())
        + r"(?:\s+group)?\s+(?:to|for)\s+(?:both|all)\s+reminders?\b",
        lower,
    )
    if global_recipient and _explicit_recipient(request_text, name):
        return True
    channel_pattern = (
        r"\b(?:email|e-mail)\b" if task_type == "EMAIL_NOTIFICATION_TASK"
        else r"\b(?:in-app|in app)\b"
    )
    clauses = _reminder_clauses(lower)
    timed_clauses = [clause for clause in clauses if re.search(
        r"\b\d+\s+(?:day|week|month)s?\s+(?:before|after)\b|" + _ON_REMINDER_TIME, clause)]
    for clause in clauses:
        reference = re.search(
            r"^\s*(?:" + re.escape(name.casefold()) + r"\s+(?:receives|gets)\s+(?:the\s+)?"
            r"|(?:use|assign)\s+" + re.escape(name.casefold()) + r"(?:\s+group)?\s+(?:to|for)\s+(?:the\s+)?)"
            r"(first|second|third)\b", clause)
        if (reference
                and not re.search(r"\b(?:not|never|without|except|avoid|instead)\b", clause)):
            index = {"first": 0, "second": 1, "third": 2}[reference.group(1)]
            if index < len(timed_clauses):
                source = timed_clauses[index]
                if (_timed_recipient_evidence(source + " to " + name, name, timing)
                        and (not re.search(r"\b(?:email|e-mail|in-app|in app)\b", source)
                             or re.search(channel_pattern, source))):
                    return True
    for index, clause in enumerate(clauses):
        has_name = bool(re.search(r"(?<!\w)" + re.escape(name.casefold()) + r"(?!\w)", clause))
        if (not has_name and index
                and re.search(r"^\s*(?:email|e-mail|in-app|in app)\s+\d+", clause)
                and not re.search(r"\b(?:to|for|notify|remind|recipient)\s+[a-z]", clause)):
            previous = clauses[index - 1]
            has_name = bool(re.search(r"(?<!\w)" + re.escape(name.casefold()) + r"(?!\w)", previous))
            if has_name and re.search(channel_pattern, previous):
                clause = clause + " to " + name.casefold()
        if not has_name:
            continue
        if not _timed_recipient_evidence(clause, name, timing):
            continue
        named_channels = bool(re.search(r"\b(?:email|e-mail|in-app|in app)\b", clause))
        if not named_channels or re.search(channel_pattern, clause):
            return True
    return False


_CONDITION_CLAUSE = re.compile(
    r"([A-Za-z_][A-Za-z0-9_]*)\s*(==|!=|>=|<=|>|<)\s*"
    r"(?:-?\d+(?:\.\d+)?|true|false|'(?:\\.|[^'\\])*'|\"(?:\\.|[^\"\\])*\")"
)
_OPERATOR_SYMBOLS = {
    "eq": "==", "is": "==", "on": "==",
    "ne": "!=", "neq": "!=", "is_not": "!=", "not_on": "!=",
    "gt": ">", "after": ">", "gte": ">=", "on_or_after": ">=",
    "lt": "<", "before": "<", "lte": "<=", "on_or_before": "<=",
}
_COMPARISON_OPERATORS = {"==", "!=", ">", ">=", "<", "<="}
_APPROVAL_COUNT_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
}
_APPROVAL_LEVEL_COUNT = re.compile(
    r"\b(\d+|one|two|three|four|five|six|seven|eight|nine|ten)"
    r"(?:[- ]level)?\s+(?:sequential\s+)?(?:human\s+)?approval(?:\s+levels?)?\b"
    r"|\b(\d+|one|two|three|four|five|six|seven|eight|nine|ten)"
    r"\s+levels?\s+of\s+(?:human\s+)?approval\b"
)
_AUTO_APPROVAL_WORDING = re.compile(
    r"\b(?:auto[- ]?approv(?:e|al|ed)|automatic(?:ally)?\s+approv(?:e|al|ed)|approv(?:e|al)\s+(?:instant(?:ly)?|automatic(?:ally)?))\b"
)
_NEGATED_AUTO_APPROVAL = re.compile(
    r"\b(?:never|do not|no|without)\s+(?:auto[- ]?approv\w*|automatic(?:ally)?\s+approv\w*|approv(?:e|al)\s+(?:instant(?:ly)?|automatic(?:ally)?))",
    re.IGNORECASE,
)
# Quantifiers and determiners that precede "request"/"leave" without naming a
# leave type. Sandbox 2026-10-22: "approval for every request" asked which leave
# type "every" meant.
_NOT_LEAVE_TYPE_WORDS = frozenset({
    "all", "any", "each", "every", "new", "this", "that", "these", "those", "my", "our", "their",
    "incoming", "pending", "submitted", "off", "timeoff", "time-off",
})


def _correction_comparisons(prior: str, latest: str) -> set[tuple[str, str, str]]:
    """Comparisons of a condition correction, bound to the condition it corrects.

    Sandbox 2026-10-22: "update condition to > 2" parsed as ("to", ">", "2"),
    which no English intent can contain, so every repair attempt failed. A
    filler-word field takes the field of the single prior condition; a
    correction naming its own field keeps it.
    """
    prior_fields = {field for field, _, _ in requested_comparisons(prior)}
    folded = "".join(char for char in unicodedata.normalize("NFD", latest)
                     if not unicodedata.combining(char)).replace("đ", "d").replace("Đ", "D")
    corrections = requested_comparisons(latest) or requested_comparisons(folded)
    if len(prior_fields) != 1:
        return corrections
    field = next(iter(prior_fields))
    return {(field if name in UNNAMED_FIELDS else name, operator, value)
            for name, operator, value in corrections}


def _correction_applied(prior: str, latest: str, translated: set[tuple[str, str, str]]) -> bool:
    """Whether the English intent applies every comparison of the correction.

    A correction that names no field ("to > 2", "thành > 3") only fixes the
    operator and value: the prior condition's field may be written in another
    language ("số ngày nghỉ") than the intent ("days"). A correction that
    names its field must match that field exactly.
    """
    prior_fields = {field for field, _, _ in requested_comparisons(prior)}
    folded = "".join(char for char in unicodedata.normalize("NFD", latest)
                     if not unicodedata.combining(char)).replace("đ", "d").replace("Đ", "D")
    corrections = requested_comparisons(latest) or requested_comparisons(folded)
    for name, operator, value in corrections:
        if (name, operator, value) in translated:
            continue
        unnamed = name in UNNAMED_FIELDS or name in prior_fields
        if not (unnamed and any(op == operator and val == value for _, op, val in translated)):
            return False
    return bool(corrections)


_APPROVAL_PLAN_SHAPES = (
    {"approvals"},
    {"condition", "approvals", "otherwise"},
    {"condition", "then", "approvals"},
)
_APPROVAL_PLAN_KEYS = frozenset().union(*_APPROVAL_PLAN_SHAPES)


def _conditional_approval_steps(plan: Any) -> list[dict[str, Any]] | None:
    """Build approval levels without model-generated graph links.

    `{condition, approvals, otherwise:"AUTO_APPROVE"}` approves through the
    levels when the condition holds and auto-approves otherwise.
    `{condition, then:"AUTO_APPROVE", approvals}` is the reverse: auto-approve
    when the condition holds, the levels otherwise (prod 2026-10-24: "sick
    leave under 2 days auto-approves, otherwise line manager then HR" had no
    plan shape, so every repair failed). `{approvals}` alone builds
    unconditional sequential levels: every request goes through each level in
    order. Without that shape a plain "manager then HR" request could only be
    expressed by inventing a condition and an auto-approval branch the human
    never asked for.
    """
    if not isinstance(plan, dict) or set(plan) not in _APPROVAL_PLAN_SHAPES:
        return None
    conditional = "condition" in plan
    approvals = plan["approvals"]
    condition = plan.get("condition")
    auto_when_true = "then" in plan
    if conditional and (not isinstance(condition, str) or not condition.strip()
                        or plan.get("then" if auto_when_true else "otherwise") != "AUTO_APPROVE"):
        return None
    if not isinstance(approvals, list) or not 1 <= len(approvals) <= 10:
        return None
    for approval in approvals:
        if not isinstance(approval, dict) or set(approval) != {"label", "actor"}:
            return None
        if not all(isinstance(approval[key], str) and approval[key].strip() for key in ("label", "actor")):
            return None
    approval_ids = [f"node_approval_{uuid4().hex[:12]}" for _ in approvals]
    levels = [{
        "id": approval_ids[index], "type": "STEP", "label": approval["label"].strip(),
        "stepExecutionMode": "SERIAL", "tasks": [{
            "id": f"task_approval_{uuid4().hex[:12]}", "type": "APPROVAL_TASK",
            "label": approval["label"].strip(), "actors": [approval["actor"].strip()],
        }],
        "targetStepId": approval_ids[index + 1] if index + 1 < len(approval_ids) else "end",
    } for index, approval in enumerate(approvals)]
    if not conditional:
        return levels
    auto_id = f"node_auto_{uuid4().hex[:12]}"
    gateway = {
        "id": f"node_gateway_{uuid4().hex[:12]}", "type": "GATEWAY", "label": "Check request condition",
        "gatewayType": "EXCLUSIVE", "transitions": [
            {"label": "true", "condition": condition,
             "targetStepId": auto_id if auto_when_true else approval_ids[0]},
            {"label": "false", "condition": None,
             "targetStepId": approval_ids[0] if auto_when_true else auto_id},
        ],
    }
    steps = [gateway, *levels]
    steps.append({
        "id": auto_id, "type": "STEP", "label": "Auto approve request",
        "stepExecutionMode": "SERIAL", "tasks": [{
            "id": f"task_auto_{uuid4().hex[:12]}", "type": "AUTO_APPROVAL_TASK",
        }], "targetStepId": "end",
    })
    return steps


def _valid_steps(steps: Any, allowed_groups: list[str], condition_fields: list[dict[str, Any]]) -> bool:
    if not isinstance(steps, list) or not steps or len(steps) > 40:
        return False
    ids = [step.get("id") for step in steps if isinstance(step, dict)]
    if len(ids) != len(steps) or any(not isinstance(item, str) or not item for item in ids):
        return False
    if len(set(ids)) != len(ids):
        return False
    step_ids = set(ids)
    targets: dict[str, list[str]] = {}
    task_ids: set[str] = set()
    allowed_fields = {
        field.get("key"): field
        for field in condition_fields
        if isinstance(field, dict) and isinstance(field.get("key"), str)
    }
    for step in steps:
        if not isinstance(step.get("label"), str) or not step["label"].strip():
            return False
        if step.get("type") not in {"STEP", "GATEWAY"}:
            return False
        target = step.get("targetStepId")
        if target is not None and target != "end" and target not in step_ids:
            return False
        if step["type"] == "STEP":
            if target is None:
                return False
            if step.get("stepExecutionMode") not in {"SERIAL", "PARALLEL"}:
                return False
            tasks = step.get("tasks")
            if not isinstance(tasks, list) or not tasks:
                return False
            if any(
                not isinstance(task, dict)
                or not isinstance(task.get("id"), str)
                or not task["id"].strip()
                or TASK_GROUPS.get(task.get("type")) is None
                or TASK_GROUPS[task["type"]] not in allowed_groups
                for task in tasks
            ):
                return False
            for task in tasks:
                if task["id"] in task_ids:
                    return False
                task_ids.add(task["id"])
            targets[step["id"]] = [target]
        else:
            if step.get("gatewayType") != "EXCLUSIVE":
                return False
            transitions = step.get("transitions")
            if not isinstance(transitions, list) or len(transitions) != 2:
                return False
            if {transition.get("label") for transition in transitions if isinstance(transition, dict)} != {"true", "false"}:
                return False
            if any(
                not isinstance(transition, dict)
                or transition.get("targetStepId") not in step_ids | {"end"}
                or (transition.get("label") == "true" and not _valid_condition(transition.get("condition"), allowed_fields))
                or (transition.get("label") == "false" and transition.get("condition") is not None)
                for transition in transitions
            ):
                return False
            targets[step["id"]] = [transition["targetStepId"] for transition in transitions]

    visited: set[str] = set()
    visiting: set[str] = set()

    def visit(step_id: str) -> bool:
        if step_id == "end":
            return True
        if step_id in visiting:
            return False
        if step_id in visited:
            return True
        visiting.add(step_id)
        if not all(visit(next_id) for next_id in targets[step_id]):
            return False
        visiting.remove(step_id)
        visited.add(step_id)
        return True

    return visit(ids[0]) and visited == step_ids


def _step_validation_hint(
    steps: list[dict[str, Any]], allowed_groups: list[str], condition_fields: list[dict[str, Any]],
) -> str:
    ids = {step["id"] for step in steps if isinstance(step, dict) and isinstance(step.get("id"), str)}
    fields = {field["key"]: field for field in condition_fields
              if isinstance(field, dict) and isinstance(field.get("key"), str)}
    for index, step in enumerate(steps):
        if not isinstance(step, dict):
            return f"Step {index + 1} must be an object."
        if not isinstance(step.get("id"), str) or not step["id"]:
            return f"Step {index + 1} needs a nonempty unique id."
        if not isinstance(step.get("label"), str) or not step["label"].strip():
            return f"Step {index + 1} needs a nonempty label."
        kind = step.get("type")
        if kind == "STEP":
            if not isinstance(step.get("targetStepId"), str) or step["targetStepId"] not in ids | {"end"}:
                return f"STEP {index + 1} needs targetStepId pointing to another step id or 'end'."
            if step.get("stepExecutionMode") not in {"SERIAL", "PARALLEL"}:
                return f"STEP {index + 1} needs stepExecutionMode 'SERIAL' or 'PARALLEL'."
            tasks = step.get("tasks")
            if not isinstance(tasks, list) or not tasks:
                return f"STEP {index + 1} needs a nonempty tasks array."
            for task in tasks:
                if not isinstance(task, dict) or not isinstance(task.get("id"), str) or not task["id"].strip():
                    return f"STEP {index + 1} has a task without a nonempty id."
                task_type = task.get("type")
                if not isinstance(task_type, str) or task_type not in TASK_GROUPS or TASK_GROUPS[task_type] not in allowed_groups:
                    return f"STEP {index + 1} task type {task_type!r} is unavailable for this event; use allowedTaskGroups."
        elif kind == "GATEWAY":
            if step.get("gatewayType") != "EXCLUSIVE":
                return f"GATEWAY {index + 1} needs gatewayType 'EXCLUSIVE'."
            transitions = step.get("transitions")
            if not isinstance(transitions, list) or len(transitions) != 2:
                return f"GATEWAY {index + 1} needs exactly true and false transitions."
            for transition in transitions:
                if not isinstance(transition, dict) or not isinstance(transition.get("targetStepId"), str) or transition["targetStepId"] not in ids | {"end"}:
                    return f"GATEWAY {index + 1} has an invalid targetStepId."
                if transition.get("label") == "true" and not _valid_condition(transition.get("condition"), fields):
                    return f"GATEWAY {index + 1} true condition must use a supported event field and operator in '${{...}}'."
                if transition.get("label") == "false" and transition.get("condition") is not None:
                    return f"GATEWAY {index + 1} false transition must have condition null."
            if {transition.get("label") for transition in transitions} != {"true", "false"}:
                return f"GATEWAY {index + 1} needs transition labels 'true' and 'false'."
        else:
            return (f"Step {index + 1} has type {kind!r}; a graph node type must be STEP or GATEWAY. "
                    "Put EMAIL_NOTIFICATION_TASK or IN_APP_NOTIFICATION_TASK inside a STEP.tasks array; "
                    "omit TRIGGER and END nodes because the editor supplies them.")
    return ("Use unique step and task IDs, start with the gateway or first step, link every branch "
            "to 'end', and avoid cycles or unreachable steps.")


def _valid_condition(condition: Any, allowed_fields: dict[str, dict[str, Any]]) -> bool:
    if not isinstance(condition, str) or not condition.startswith("${") or not condition.endswith("}"):
        return False
    expression = condition[2:-1].strip()
    clauses = re.split(r"\s*(?:&&|\|\|)\s*", expression)
    matches = [_CONDITION_CLAUSE.fullmatch(clause.strip()) for clause in clauses]
    if not matches or any(match is None or match.group(1) not in allowed_fields for match in matches):
        return False
    for match in matches:
        field = allowed_fields[match.group(1)]
        operators = field.get("operators")
        if isinstance(operators, list) and operators:
            supported = {_OPERATOR_SYMBOLS.get(operator, operator) for operator in operators if isinstance(operator, str)}
        elif operators is None or operators == []:
            value_type = field.get("valueType")
            if not isinstance(value_type, str):
                return False
            if value_type in {"number", "integer", "float", "double", "date"}:
                supported = _COMPARISON_OPERATORS
            elif value_type in {"string", "boolean"}:
                supported = {"==", "!="}
            else:
                return False
        else:
            return False
        if match.group(2) not in supported:
            return False
    return True


def _description_matches_steps(description: str, steps: list[dict[str, Any]]) -> bool:
    without_negated_auto = _NEGATED_AUTO_APPROVAL.sub("", description.lower())
    summary = re.sub(
        r"\b(?:no|without|do not|never)\s+(?:conditions?|conditional\s+branches?|branches?|branching)\b",
        "",
        without_negated_auto,
    )
    by_id = {step["id"]: step for step in steps}
    memo: dict[str, int] = {}

    def approval_levels(step_id: str) -> int:
        if step_id == "end":
            return 0
        if step_id in memo:
            return memo[step_id]
        step = by_id[step_id]
        if step["type"] == "STEP":
            own_level = int(any(task["type"] == "APPROVAL_TASK" for task in step["tasks"]))
            result = own_level + approval_levels(step["targetStepId"])
        else:
            result = max(approval_levels(transition["targetStepId"]) for transition in step["transitions"])
        memo[step_id] = result
        return result

    level_count = approval_levels(steps[0]["id"])
    task_types = [
        task.get("type")
        for step in steps if step.get("type") == "STEP"
        for task in step["tasks"]
    ]
    if re.search(r"\b(?:conditions?|conditional|branches?|branching)\b", summary) and not any(
        step.get("type") == "GATEWAY" for step in steps
    ):
        return False
    if any(word in summary for word in ("multi-level", "multilevel", "tiered")) and level_count < 2:
        return False
    count_match = _APPROVAL_LEVEL_COUNT.search(summary)
    if count_match:
        count_text = count_match.group(1) or count_match.group(2)
        required_count = int(count_text) if count_text.isdigit() else _APPROVAL_COUNT_WORDS[count_text]
        if level_count < required_count:
            return False
    if _AUTO_APPROVAL_WORDING.search(summary) and "AUTO_APPROVAL_TASK" not in task_types:
        return False
    return True


def _original_branch_requires_manual_configuration(request_text: str) -> bool:
    """A model restatement cannot erase a concrete condition on the else branch."""
    folded = "".join(char for char in unicodedata.normalize("NFD", request_text.casefold())
                     if not unicodedata.combining(char)).replace("đ", "d")
    branches = re.split(r"\b(?:otherwise|else|nguoc lai|neu khong)\b", folded, maxsplit=1)
    if len(branches) != 2:
        return False
    first, second = (requested_comparisons(branch) for branch in branches)
    if not second:
        return False
    return len(first) != 1 or len(second) != 1 or second != {
        (field, OPPOSITE_OPERATOR[operator], value) for field, operator, value in first
    }


def _gateway_intent_hint(request_text: str, steps: Any) -> str | None:
    """A repair hint naming the gateway condition the English intent failed to state.

    The generic hint gave the model nothing to change: on sandbox (2026-10-23)
    "requests under 8 days ... 8 days or more" was resent unchanged three times.
    """
    conditions = [transition["condition"] for step in (steps if isinstance(steps, list) else [])
                  if isinstance(step, dict) and step.get("type") == "GATEWAY"
                  for transition in step.get("transitions") or []
                  if isinstance(transition, dict) and transition.get("label") == "true"
                  and isinstance(transition.get("condition"), str)]
    if len(conditions) != 1:
        return None
    gateway = requested_comparisons(conditions[0])
    stated = requested_comparisons(request_text)
    expected = conditions[0].strip().removeprefix("${").removesuffix("}").strip()
    form = (f"State it in request_intent_english as one sentence: 'If {expected}, <outcome when true>; "
            "otherwise <outcome when false>.' Keep the comparison symbolic and use the human's requested "
            "condition; change the graph too if it does not match the human request.")
    if not stated:
        return f"request_intent_english states no comparison for the gateway condition {conditions[0]}. " + form
    if gateway and not stated & (gateway | {complement(comparison) for comparison in gateway}):
        stated_text = ", ".join(sorted(symbolic(comparison) for comparison in stated))
        return (f"request_intent_english compares {stated_text}, but the gateway checks {conditions[0]}. "
                + form)
    return None


def _request_matches_steps(
    request_text: str, steps: list[dict[str, Any]], leave_type_value: str | None = None,
    leave_type_excluded: bool = False, leave_type_names: set[str] | None = None,
) -> bool:
    if not _description_matches_steps(request_text, steps):
        return False
    has_auto_task = any(task["type"] == "AUTO_APPROVAL_TASK" for step in steps if step["type"] == "STEP" for task in step["tasks"])
    positive_auto_request = _AUTO_APPROVAL_WORDING.search(_NEGATED_AUTO_APPROVAL.sub("", request_text).lower())
    if has_auto_task and not positive_auto_request:
        return False
    sentence_bans = re.finditer(
        r"(?:^|[.!?]\s*)(?:never|do not|no|without)\s+"
        r"(?:auto[- ]?approv\w*|automatic(?:ally)?\s+approv\w*|approv(?:e|al)\s+(?:instant(?:ly)?|automatic(?:ally)?))",
        request_text,
        re.IGNORECASE,
    )
    for ban in sentence_bans:
        qualifier = re.split(r"[.;!?]", request_text[ban.end():], maxsplit=1)[0]
        branch_scoped = re.search(
            r"\b(?:on (?:that|this|the) branch|in that case)\b",
            qualifier,
            re.IGNORECASE,
        )
        if has_auto_task and not branch_scoped:
            return False
    if re.search(r"\bif\b", request_text, re.IGNORECASE) and not any(
        step["type"] == "GATEWAY" for step in steps
    ):
        return False
    requested_branches = re.split(r"\b(?:otherwise|else)\b", request_text, maxsplit=1, flags=re.IGNORECASE)
    if len(requested_branches) == 1 and not re.search(r"\bif\b", request_text, re.IGNORECASE):
        # "under 8 days need manager approval, with automatic approval for
        # 8 days or more" states both branches without "if"/"otherwise".
        requested_branches = list(complementary_clauses(request_text) or requested_branches)
    if len(requested_branches) == 1:
        first_if =re.search(r"\bif\s+", request_text, re.IGNORECASE)
        first_if_starts_second_branch = bool(first_if and requested_comparisons(request_text[:first_if.start()]))
        remainder_offset = 0 if first_if_starts_second_branch else first_if.end() if first_if else len(request_text)
        remainder = request_text[remainder_offset:]
        second_if = re.search(r"[.;!?]\s*if\s+", remainder, re.IGNORECASE)
        if second_if:
            first_clause = request_text[:remainder_offset + second_if.start()]
            second_clause = remainder[second_if.end():]
            first_comparisons = requested_comparisons(first_clause)
            second_parts = re.split(
                r",|\bthen\b|(?=\b(?:auto[- ]?approv\w*|automatically\s+approve|require|request)\b)",
                second_clause, maxsplit=1, flags=re.IGNORECASE)
            second_condition = second_parts[0]
            second_comparisons = requested_comparisons(second_condition)
            complementary = (
                len(second_parts) == 2 and len(first_comparisons) == len(second_comparisons) == 1
                and second_comparisons == {
                    (field, OPPOSITE_OPERATOR[operator], value)
                    for field, operator, value in first_comparisons
                }
            )
            if not complementary:
                return False
            requested_branches = [first_clause, second_parts[1]]
    if_clause = requested_branches[0]
    comparisons = requested_comparisons(if_clause)
    if len(requested_branches) == 2 and (
        re.search(r"\bif\b", requested_branches[1], re.IGNORECASE)
        or SYMBOLIC_COMPARISON.search(requested_branches[1])
        or requested_comparisons(requested_branches[1])
    ):
        else_comparisons = requested_comparisons(requested_branches[1])
        if len(comparisons) != 1 or len(else_comparisons) != 1:
            return False
        field, operator, value = next(iter(comparisons))
        if else_comparisons != {(field, OPPOSITE_OPERATOR[operator], value)}:
            return False
    if leave_type_value is not None:
        leave_type_operators = {operator for field, operator, _ in comparisons if field == "leave_type"}
        if not leave_type_operators:
            leave_type_operators = {"!=" if leave_type_excluded else "=="}
        comparisons = {comparison for comparison in comparisons if comparison[0] != "leave_type"}
        comparisons.update(("leave_type", operator, leave_type_value) for operator in leave_type_operators)
    by_id = {step["id"]: step for step in steps}

    def path_content(step_id: str) -> tuple[int, bool]:
        if step_id == "end":
            return 0, False
        step = by_id[step_id]
        if step["type"] == "GATEWAY":
            paths = [path_content(transition["targetStepId"]) for transition in step["transitions"]]
            return max(levels for levels, _ in paths), any(auto for _, auto in paths)
        levels, auto = path_content(step["targetStepId"])
        return levels + int(any(task["type"] == "APPROVAL_TASK" for task in step["tasks"])), auto or any(
            task["type"] == "AUTO_APPROVAL_TASK" for task in step["tasks"]
        )

    def action_matches(text: str, target: str) -> bool:
        levels, auto = path_content(target)
        negated_auto = bool(_NEGATED_AUTO_APPROVAL.search(text))
        positive_text = _NEGATED_AUTO_APPROVAL.sub("", text)
        if negated_auto and auto:
            return False
        if _AUTO_APPROVAL_WORDING.search(positive_text.lower()):
            return auto and levels == 0
        if re.search(r"\bapprov(?:e|al)\b", positive_text, re.IGNORECASE):
            count_match = _APPROVAL_LEVEL_COUNT.search(positive_text.lower())
            count_text = (count_match.group(1) or count_match.group(2)) if count_match else None
            required = (int(count_text) if count_text.isdigit() else _APPROVAL_COUNT_WORDS[count_text]) if count_text else 1
            sequential_approvals = re.search(
                r"\bfirst\b[^.;!?]*?\bapproval\b\s*,?\s*then\b[^.;!?]*?\bapproval\b|"
                r"\bapproval\b\s+first\s*,?\s*then\b[^.;!?]*?\bapproval\b",
                positive_text, re.IGNORECASE,
            )
            if sequential_approvals:
                required = max(required, 2)
            return levels >= required and not auto
        return True

    if not comparisons:
        return action_matches(request_text, steps[0]["id"])

    inverse = None
    if len(comparisons) == 1:
        field, operator, value = next(iter(comparisons))
        inverse = (field, OPPOSITE_OPERATOR[operator], value)
    for step in steps:
        if step["type"] != "GATEWAY":
            continue
        true_transition = next(transition for transition in step["transitions"] if transition["label"] == "true")
        false_transition = next(transition for transition in step["transitions"] if transition["label"] == "false")
        true_comparisons = requested_comparisons(true_transition["condition"])
        if comparisons == true_comparisons:
            if len(comparisons) > 1:
                connector_text = if_clause
                for name in sorted(leave_type_names or (), key=len, reverse=True):
                    connector_text = re.sub(r"(?<!\w)" + re.escape(name) + r"(?!\w)", "", connector_text, flags=re.IGNORECASE)
                requested_connector = "||" if re.search(r"\bor\b", connector_text, re.IGNORECASE) else "&&"
                if requested_connector not in true_transition["condition"]:
                    continue
            if_target, else_target = true_transition["targetStepId"], false_transition["targetStepId"]
        elif inverse is not None and true_comparisons == {inverse}:
            if_target, else_target = false_transition["targetStepId"], true_transition["targetStepId"]
        else:
            continue
        return action_matches(requested_branches[0], if_target) and (
            len(requested_branches) == 1 or action_matches(requested_branches[1], else_target)
        )
    return False


async def _leave_type_options(
    app_id: str, event_key: str, context: RequestContext, http_client: HttpClient,
) -> list[dict[str, str]] | None:
    async with http_client.session() as client:
        status, payload = await request_json(
            client, "POST", f"{context.api_base_url}/v1/wes/workflow-events",
            json_data={"app_ids": [app_id]}, headers=context.headers,
        )
        events = payload.get("data") if isinstance(payload, dict) else payload
        if status != 200 or not isinstance(events, list):
            return None
        matches = [event for event in events if isinstance(event, dict)
                   and event.get("appId", event.get("app_id")) == app_id
                   and event.get("eventKey", event.get("event_key")) == event_key
                   and event.get("status") == "ACTIVE"]
        if len(matches) != 1 or not matches[0].get("id"):
            return None
        status, payload = await request_json(
            client, "GET", f"{context.api_base_url}/v1/wes/workflow-events/{matches[0]['id']}",
            headers=context.headers,
        )
    event = payload.get("data", payload) if isinstance(payload, dict) else payload
    if status != 200 or not isinstance(event, dict):
        return None
    if event.get("appId", event.get("app_id")) != app_id or event.get("eventKey", event.get("event_key")) != event_key:
        return None
    options = [option for field in event.get("conditionFields", event.get("condition_fields")) or []
               if isinstance(field, dict) and field.get("key") == "leave_type"
               for option in ((field.get("ui") or {}).get("options") or [])
               if isinstance(option, dict)]
    return [{"name": option["name"], "value": str(option["value"])} for option in options
            if isinstance(option.get("name"), str) and option.get("value")]


def _match_leave_type(request_text: str, options: list[dict[str, str]]) -> tuple[str | None, bool]:
    matching = [
        (match.start(), match.end(), str(option["value"]))
        for option in options
        for match in re.finditer(r"(?<!\w)" + re.escape(option["name"]) + r"(?!\w)", request_text, re.IGNORECASE)
    ]
    longest = sorted(matching, key=lambda item: item[1] - item[0], reverse=True)
    selected: list[tuple[int, int, str]] = []
    for candidate in longest:
        if not any(candidate[0] >= prior[0] and candidate[1] <= prior[1] for prior in selected):
            selected.append(candidate)
    values = {item[2] for item in selected}
    return (next(iter(values)) if len(values) == 1 else None, bool(selected))


def _is_uuid(value: str) -> bool:
    try:
        return str(UUID(value)) == value.lower()
    except ValueError:
        return False


def _valid_reminder_trigger(trigger: Any, event: dict[str, Any], event_key: str) -> bool:
    if not isinstance(trigger, dict) or trigger.get("type") != "DATE_BASED":
        return False
    if set(trigger) != {"type", "config"}:
        return False
    if event.get("triggerType") != "DATE_BASED":
        return False
    config = trigger.get("config")
    event_config = event.get("triggerConfig")
    if not isinstance(config, dict) or not isinstance(event_config, dict):
        return False
    if set(config) != {"triggerDefinitionKey", "dateFieldKey", "operator", "offsetValue", "offsetUnit", "timezone"}:
        return False
    fields = event_config.get("dateFields")
    available = {field.get("key") for field in fields if isinstance(field, dict)} if isinstance(fields, list) else set()
    if (not available or not isinstance(config.get("dateFieldKey"), str)
            or config["dateFieldKey"] not in available):
        return False
    if config.get("triggerDefinitionKey") != event_key or config.get("operator") != "ON":
        return False
    if type(config.get("offsetValue")) is not int or config["offsetValue"] != 0 or config.get("offsetUnit") != "DAYS":
        return False
    timezone = config.get("timezone")
    if not isinstance(timezone, str) or not timezone:
        return False
    try:
        ZoneInfo(timezone)
    except (KeyError, ValueError, ZoneInfoNotFoundError):
        return False
    return True


def _normalize_reminder_trigger(trigger: Any, event_key: str) -> Any:
    """Accept the unambiguous flat date trigger emitted by older tool callers."""
    if not isinstance(trigger, dict) or trigger.get("type") != "DATE_BASED" or "config" in trigger:
        return trigger
    keys = {"type", "eventKey", "triggerDefinitionKey", "dateFieldKey", "operator",
            "offsetValue", "offsetUnit", "timezone"}
    if not set(trigger) <= keys or trigger.get("eventKey", event_key) != event_key:
        return trigger
    config = {key: value for key, value in trigger.items() if key not in {"type", "eventKey"}}
    config.setdefault("triggerDefinitionKey", event_key)
    return {"type": "DATE_BASED", "config": config}


def _reminder_plan_graph(plan: Any, event: dict[str, Any], event_key: str):
    """Build editor transport mechanically; all existing validators still run."""
    if not isinstance(plan, dict) or set(plan) - {"timezone", "date_field_key", "reminders"}:
        return None
    timezone = plan.get("timezone")
    reminders = plan.get("reminders")
    if not isinstance(timezone, str) or not timezone or not isinstance(reminders, list) or not reminders:
        return None
    config = event.get("triggerConfig")
    fields = config.get("dateFields") if isinstance(config, dict) else None
    keys = [field["key"] for field in fields or []
            if isinstance(field, dict) and isinstance(field.get("key"), str) and field["key"]]
    field = plan.get("date_field_key")
    if field is None and len(keys) == 1:
        field = keys[0]
    if not isinstance(field, str) or field not in keys:
        return None
    trigger = {"type": "DATE_BASED", "config": {
        "triggerDefinitionKey": event_key, "dateFieldKey": field, "operator": "ON",
        "offsetValue": 0, "offsetUnit": "DAYS", "timezone": timezone,
    }}
    steps = []
    for item in reminders:
        required = {"timing", "channel", "title", "content"}
        if not isinstance(item, dict) or not required <= set(item) or set(item) - (required | {"actors"}):
            return None
        channel = item["channel"]
        if not isinstance(channel, str) or channel not in {"EMAIL", "IN_APP"}:
            return None
        task_type = "EMAIL_NOTIFICATION_TASK" if channel == "EMAIL" else "IN_APP_NOTIFICATION_TASK"
        task_config = {"type": task_type, "content": item["content"],
                       "emailSubject" if channel == "EMAIL" else "title": item["title"]}
        steps.append({"id": "reminder_" + uuid4().hex, "type": "STEP", "label": item["title"],
                      "stepExecutionMode": "SERIAL", "triggerTiming": item["timing"],
                      "tasks": [{"id": "notification_" + uuid4().hex, "type": task_type,
                                 "actors": item.get("actors", []), "config": task_config}]})
    for index, step in enumerate(steps):
        step["targetStepId"] = steps[index + 1]["id"] if index + 1 < len(steps) else "end"
    return trigger, steps


def _normalize_notification_step(step: Any) -> Any:
    """Map one complete legacy notification node to the editor STEP contract."""
    if not isinstance(step, dict) or str(step.get("type", "")).upper() != "NOTIFICATION":
        return step
    allowed = {"id", "type", "name", "triggerTiming", "timing", "config", "nextSteps"}
    config = step.get("config")
    timing = step.get("triggerTiming", step.get("timing"))
    next_steps = step.get("nextSteps")
    if (not set(step) <= allowed or not isinstance(config, dict) or not isinstance(timing, dict)
            or ("triggerTiming" in step and "timing" in step and step["triggerTiming"] != step["timing"])
            or not isinstance(next_steps, list) or len(next_steps) != 1
            or not isinstance(next_steps[0], str)
            or not isinstance(step.get("id"), str) or not step["id"]
            or not isinstance(step.get("name"), str) or not step["name"].strip()):
        return step
    if set(config) - {"channel", "recipients", "subject", "title", "body"}:
        return step
    channel = config.get("channel")
    if not isinstance(channel, str):
        return step
    task_type = {"EMAIL": "EMAIL_NOTIFICATION_TASK", "IN_APP": "IN_APP_NOTIFICATION_TASK"}.get(channel)
    recipients = config.get("recipients")
    if task_type is None or not isinstance(recipients, list) or not all(isinstance(actor, str) for actor in recipients):
        return step
    if set(timing) != {"offsetValue", "offsetUnit", "direction"}:
        return step
    if (not isinstance(timing["direction"], str)
            or type(timing["offsetValue"]) is not int
            or not isinstance(timing["offsetUnit"], str)):
        return step
    normalized_timing = {"operator": timing["direction"], "value": timing["offsetValue"],
                         "unit": timing["offsetUnit"]}
    task_config = {"type": task_type, "content": config.get("body")}
    if task_type == "EMAIL_NOTIFICATION_TASK":
        task_config["emailSubject"] = config.get("subject")
    else:
        task_config["title"] = config.get("title", step["name"])
    return {
        "id": step["id"], "type": "STEP", "label": step["name"],
        "stepExecutionMode": "SERIAL", "triggerTiming": normalized_timing,
        "tasks": [{"id": f"{step['id']}_task", "type": task_type,
                   "actors": recipients, "config": task_config}],
        "targetStepId": next_steps[0],
    }


def _valid_reminder_steps(steps: list[dict[str, Any]]) -> bool:
    timed = 0
    for step in steps:
        if step["type"] != "STEP":
            continue
        timing = step.get("triggerTiming")
        if not isinstance(timing, dict):
            return False
        if timing.get("operator") == "ON":
            if set(timing) != {"operator"}:
                return False
        elif timing.get("operator") in {"BEFORE", "AFTER"}:
            if (set(timing) != {"operator", "value", "unit"}
                    or type(timing["value"]) is not int or timing["value"] <= 0
                    or timing["unit"] not in {"DAYS", "WEEKS", "MONTHS"}):
                return False
        else:
            return False
        timed += 1
        for task in step["tasks"]:
            if task["type"] not in {"EMAIL_NOTIFICATION_TASK", "IN_APP_NOTIFICATION_TASK"}:
                return False
            config = task.get("config")
            if not isinstance(config, dict) or config.get("type") != task["type"]:
                return False
            if not isinstance(config.get("content"), str) or not config["content"].strip():
                return False
            title_key = "emailSubject" if task["type"] == "EMAIL_NOTIFICATION_TASK" else "title"
            if not isinstance(config.get(title_key), str) or not config[title_key].strip():
                return False
    return timed > 0


async def _server_preflight(
    draft: dict[str, Any], context: RequestContext, http_client: HttpClient | None,
) -> dict[str, Any] | None:
    if http_client is None:
        return error_result("workflow_server_validation_unavailable")
    try:
        async with http_client.session() as client:
            status, payload = await request_json(
                client, "POST", f"{context.api_base_url}/v1/wes/workflows/validate",
                json_data=_wire_keys(draft), headers=context.headers,
            )
    except Exception:
        return error_result("workflow_server_validation_unavailable")
    result = payload.get("data", payload) if isinstance(payload, dict) else payload
    if status == 200 and isinstance(result, dict) and result.get("valid") is True:
        return None
    response = error_result("workflow_server_validation_failed")
    if isinstance(payload, dict):
        code = payload.get("errorCode") or payload.get("error_code")
        message = payload.get("message")
        if isinstance(code, str):
            response["validation_code"] = code[:100]
        if isinstance(message, str):
            response["hint"] = message[:500]
    # agent-service's exec bridge retains `data` on tool errors. Keep the
    # bounded WES diagnostics there so the model can repair the next draft.
    response["data"] = {
        key: response[key] for key in ("validation_code", "hint") if key in response
    }
    return response


def _reminder_request_matches_steps(request_text: str, steps: list[dict[str, Any]]) -> bool:
    requested = {
        (direction.upper(), int(value), unit.upper() + "S")
        for value, unit, direction in re.findall(
            r"\b(\d+)\s+(day|week|month)s?\s+(before|after)\b",
            request_text, re.IGNORECASE,
        )
    }
    actual = {
        (timing["operator"], timing.get("value"), timing.get("unit"))
        for step in steps if step["type"] == "STEP"
        for timing in [step["triggerTiming"]]
    }
    if not requested <= actual:
        return False
    if re.search(_ON_REMINDER_TIME, request_text, re.IGNORECASE):
        if not any(timing[0] == "ON" for timing in actual):
            return False
    types = {task["type"] for step in steps if step["type"] == "STEP" for task in step["tasks"]}
    if re.search(r"\bemail\b", request_text, re.IGNORECASE) and "EMAIL_NOTIFICATION_TASK" not in types:
        return False
    if re.search(r"\b(?:in-app|in app)\b", request_text, re.IGNORECASE) and "IN_APP_NOTIFICATION_TASK" not in types:
        return False
    # A global channel count is insufficient: email at day 14 and in-app at
    # day 3 must not be silently swapped while both task types still exist.
    requested_pairs: list[tuple[str, int | None, str | None, str]] = []
    for clause in _reminder_clauses(request_text):
        timing = re.search(r"\b(\d+)\s+(day|week|month)s?\s+(before|after)\b", clause)
        on_date = re.search(_ON_REMINDER_TIME, clause)
        channels = [
            task_type for task_type, pattern in (
                ("EMAIL_NOTIFICATION_TASK", r"\b(?:email|e-mail)\b"),
                ("IN_APP_NOTIFICATION_TASK", r"\b(?:in-app|in app)\b"),
            ) if re.search(pattern, clause)
        ]
        if channels and (timing or on_date):
            expected_timing = (
                (timing.group(3).upper(), int(timing.group(1)), timing.group(2).upper() + "S")
                if timing else ("ON", None, None)
            )
            requested_pairs.extend((*expected_timing, channel) for channel in channels)
    actual_pairs = [
        (step["triggerTiming"]["operator"], step["triggerTiming"].get("value"),
         step["triggerTiming"].get("unit"), task["type"])
        for step in steps if step["type"] == "STEP" for task in step["tasks"]
    ]
    wanted = Counter(requested_pairs)
    actual = Counter(actual_pairs)
    if any(actual[pair] < count for pair, count in wanted.items()):
        return False
    named_times = {pair[:3] for pair in requested_pairs}
    all_times = set(requested)
    if re.search(_ON_REMINDER_TIME, request_text, re.IGNORECASE):
        all_times.add(("ON", None, None))
    if named_times == all_times and wanted and actual != wanted:
        return False
    return True


def _reminder_clauses(request_text: str) -> list[str]:
    def has_timing(value: str) -> bool:
        return bool(re.search(r"\b\d+\s+(?:day|week|month)s?\s+(?:before|after)\b|" + _ON_REMINDER_TIME, value))

    clauses: list[str] = []
    for fragment in re.split(r"[,.;!?]|\bthen\b", request_text.casefold()):
        parts = re.split(r"\band\b", fragment)
        current = parts[0]
        for part in parts[1:]:
            current_channels = re.findall(r"\b(?:email|e-mail|in-app|in app)\b", current)
            part_channels = re.findall(r"\b(?:email|e-mail|in-app|in app)\b", part)
            if (has_timing(current) and has_timing(part)) or (current_channels and part_channels):
                if not has_timing(current) and has_timing(part):
                    shared_time = re.search(
                        r"\b\d+\s+(?:day|week|month)s?\s+(?:before|after)\b[^,.;!?]*"
                        "|" + _ON_REMINDER_TIME,
                        part,
                    )
                    if shared_time:
                        current += " " + shared_time.group()
                clauses.append(current)
                if not part_channels and current_channels:
                    part = " ".join(current_channels) + " " + part
                current = part
            else:
                current += " and " + part
        clauses.append(current)
    return clauses


async def run(task_args: dict[str, Any], context: RequestContext, http_client: HttpClient):
    # An empty structured invocation resolves to None at the shared CLI bridge.
    # Return the normal missing-input diagnostic rather than a Python traceback.
    if not isinstance(task_args, dict):
        task_args = {}
    headers = getattr(context, "request_headers", {}) or {}
    human = headers.get("x-agent-user-request-text", "")
    if isinstance(human, str) and headers.get("x-agent-workflow-continuation") != "true":
        folded = "".join(char for char in unicodedata.normalize("NFD", human.casefold())
                         if not unicodedata.combining(char)).replace("\u0111", "d")
        asks = re.search(r"\bask\b|\b(?:hay )?hoi\b", folded)
        missing = re.search(
            r"\bmissing recipient\b|\brecipient (?:is |still )?missing\b"
            r"|\bnot chosen (?:a |any |the )?recipients?\b"
            r"|\bnguoi nhan (?:con )?thieu\b"
            r"|\bwho (?:receives?|gets?) (?:the )?(?:second|third|next) (?:in-app )?reminder\b",
            folded,
        )
        if asks and missing:
            # The human has explicitly left a recipient choice open. Schema
            # repair must not run ahead of that choice or consume its budget.
            return _clarification_result("workflow_reminder_recipient_unrequested", "reminder_recipient",
                "Ask one focused recipient question with a Suggested prompt preserving all known details. "
                "Do not choose a recipient or attempt a graph until the human answers.", resolve_first=False)
    # Recover metadata placed inside a compact plan without changing its value
    # or inventing a choice. Keep all graph/business fields under validation.
    for plan_key in ("reminder_plan_json", "approval_plan_json"):
        raw = task_args.get(plan_key)
        try:
            plan = json.loads(raw) if isinstance(raw, str) else raw
        except ValueError:
            continue
        if not isinstance(plan, dict):
            continue
        metadata = {key: plan[key] for key in ("name", "app_id", "event_key", "request_intent_english") if key in plan}
        if not metadata:
            continue
        if any(key in task_args and task_args[key] != value for key, value in metadata.items()):
            return {**error_result("workflow_plan_metadata_conflict"), "data": {
                "hint": "Plan metadata conflicts with top-level args. Supply one consistent name/app_id/event_key/request_intent_english at top level."}}
        task_args = {**task_args, **metadata, plan_key: {key: value for key, value in plan.items() if key not in metadata}}
    if "timezone" in task_args and "reminder_plan_json" not in task_args:
        return {**error_result("workflow_timezone_requires_reminder_plan"), "data": {
            "hint": "Top-level timezone is supported only as compatibility input for reminder_plan_json. For legacy transport put it in trigger_json."}}
    if "timezone" in task_args and "reminder_plan_json" in task_args:
        raw = task_args["reminder_plan_json"]
        try:
            plan = json.loads(raw) if isinstance(raw, str) else raw
        except ValueError:
            plan = None
        if isinstance(plan, dict):
            if "timezone" in plan and plan["timezone"] != task_args["timezone"]:
                return {**error_result("workflow_plan_metadata_conflict"), "data": {
                    "hint": "Top-level timezone conflicts with reminder_plan_json.timezone. Preserve the user's explicit timezone."}}
            task_args = {**task_args, "reminder_plan_json": {**plan, "timezone": task_args["timezone"]}}
    name = str(task_args.get("name") or "").strip()
    app_id = str(task_args.get("app_id") or "").strip()
    event_key = str(task_args.get("event_key") or "").strip()
    if not app_id and event_key and context is not None:
        # app_id is transport metadata for an already chosen exact event. Only
        # a unique context option can supply it; never default an event/app.
        exact = [event for event in _context_events(context) if event.get("eventKey") == event_key]
        if len(exact) == 1 and isinstance(exact[0].get("appId"), str):
            app_id = exact[0]["appId"].strip()
    if not name or not app_id or not event_key:
        hint = ("Call exec with path 'skills/workflow/generate_workflow_draft/scripts/generate_workflow_draft.py' "
                "and args containing name, exact app_id and event_key from workflow_options.events, "
                "reminder_plan_json for date-based reminders, or legacy trigger_json plus steps_json, "
                "or the complete steps_json array "
                "or a conditional approval_plan_json object. "
                "A command-only call has no draft arguments and cannot open the editor.")
        missing = [key for key, value in (("name", name), ("app_id", app_id), ("event_key", event_key)) if not value]
        hint += (" Use the exact listed field names. Compose a neutral display name when the human did not specify one; "
                 "preserve any explicitly requested name. Keep timezone inside reminder_plan_json, not top-level args.")
        if "reminder_plan_json" in task_args:
            hint += (" Repair the COMPLETE call now, including the reminder plan: "
                     "reminder_plan_json must contain timezone and reminders. Each reminder requires "
                     "timing {operator: BEFORE or AFTER, value: positive integer, unit: DAYS/WEEKS/MONTHS} "
                     "or timing {operator: ON}, channel EMAIL or IN_APP, actors as exact catalog actor keys, "
                     "title and content. Do not use days_before, offset_direction or recipient_group.")
        return {**error_result("workflow_name_app_and_event_required"), "data": {
            "missing_fields": missing, "hint": hint}}
    # A mixed compact/legacy call cannot be repaired one trigger field at a
    # time. Reject the transport conflict before trigger validation so the model
    # receives one complete repair instruction, without dropping any graph.
    if task_args.get("approval_plan_json") is not None:
        conflicts = [key for key in ("steps_json", "trigger_json") if task_args.get(key) is not None]
        if conflicts:
            return {**error_result("workflow_approval_plan_invalid"), "data": {
                "hint": _APPROVAL_PLAN_REPAIR_HINT, "conflicting_fields": conflicts}}
    matches = [
        event for event in _context_events(context)
        if event.get("appId") == app_id and event.get("eventKey") == event_key
    ]
    if not matches and http_client is not None:
        try:
            async with http_client.session() as client:
                status, payload = await request_json(
                    client, "POST", f"{context.api_base_url}/v1/wes/workflow-events",
                    json_data={"app_ids": [app_id]}, headers=context.headers,
                )
            events = payload.get("data") if isinstance(payload, dict) else payload
            if status == 200 and isinstance(events, list):
                matches = [
                    {
                        "appId": event.get("appId", event.get("app_id")),
                        "eventKey": event.get("eventKey", event.get("event_key")),
                        "eventName": event.get("eventName", event.get("event_name")),
                        "allowedTaskGroups": event.get("allowedTaskGroups", event.get("allowed_task_groups")),
                        "conditionFields": event.get("conditionFields", event.get("condition_fields")),
                        "triggerType": event.get("triggerType", event.get("trigger_type")),
                        "triggerConfig": event.get("triggerConfig", event.get("trigger_config")),
                    }
                    for event in events if isinstance(event, dict)
                    and event.get("status") == "ACTIVE"
                    and event.get("appId", event.get("app_id")) == app_id
                    and event.get("eventKey", event.get("event_key")) == event_key
                ]
        except Exception:
            pass
    if len(matches) != 1:
        return _clarification_result("workflow_event_missing_or_ambiguous", "event")
    request_text = _context_data(context).get("workflow_request_text")
    current_user_text = context.request_headers.get("x-agent-user-request-text")
    original_request_text = (current_user_text if isinstance(current_user_text, str) and current_user_text.strip()
                             else request_text if isinstance(request_text, str) and request_text.strip() else None)
    # Home supplies authenticated wording in the header, not necessarily in
    # client context. It must govern graph checks even when English intent is
    # omitted; otherwise a model could silently drop a condition or reminder.
    request_text = original_request_text or request_text
    if original_request_text and not _requested_step_evidence(original_request_text, matches[0]):
        return _clarification_result("workflow_steps_required", "steps",
            "The human request names no concrete steps yet. Ask which steps and actors to use; "
            "an event alone does not authorize an example approval graph.", resolve_first=False)
    condition_revision = None
    if original_request_text and headers.get("x-agent-workflow-continuation") == "true":
        prior, separator, latest = original_request_text.rpartition("\n\n")
        folded_latest = "".join(char for char in unicodedata.normalize("NFD", latest.casefold())
                                 if not unicodedata.combining(char)).replace("\u0111", "d")
        if (separator and re.match(r"(?:please\s+)?(?:change|update|replace|revise)\s+(?:the\s+)?condition\b"
                                   r"|(?:hay\s+)?(?:doi|sua)\s+dieu kien\b", folded_latest.strip())
                and len(_correction_comparisons(prior, latest)) == 1):
            condition_revision = (prior, latest)
    # A continuation joins separate human messages with blank lines. Judge each
    # message on its own: "otherwise auto approve" in the first request and
    # "update condition to > 2" in a later one are not an else-branch condition.
    branch_requests = condition_revision or (
        tuple(part for part in original_request_text.split("\n\n") if part.strip())
        if original_request_text and headers.get("x-agent-workflow-continuation") == "true"
        else (original_request_text,))
    if original_request_text and any(_original_branch_requires_manual_configuration(text) for text in branch_requests):
        return _clarification_result("workflow_request_graph_mismatch", "branch",
            "The original human request has a non-complementary condition in the else branch. "
            "This needs manual editor configuration. Explain that limitation and ask whether the user "
            "wants a supported alternative; do not drop the condition or retry a simplified draft.",
            resolve_first=False)
    raw_reminder_plan = task_args.get("reminder_plan_json")
    if raw_reminder_plan is not None:
        hint = ("Use reminder_plan_json {timezone:<IANA>,date_field_key:<exact catalog key>,reminders:["
                "{timing:{operator:'BEFORE',value:7,unit:'DAYS'},channel:'EMAIL',actors:[<catalog actor_key>],"
                "title:<nonempty subject/title>,content:<nonempty message>}]}. "
                "For ON use timing:{operator:'ON'}. Omit trigger_json, steps_json and approval_plan_json. "
                "Include request_intent_english for the whole combined user request. "
                "Write neutral draft title and content yourself; do not ask the user for these display fields. "
                "If recipients were already supplied, repair missing schema fields now without another confirmation. "
                "If any reminder has no recipient chosen by the user, stop generating and ask "
                "one focused question with Suggested prompt; do not fill a placeholder or copy another recipient.")
        plan = None
        try:
            plan = json.loads(raw_reminder_plan) if isinstance(raw_reminder_plan, str) else raw_reminder_plan
            built = _reminder_plan_graph(plan, matches[0], event_key)
        except (TypeError, ValueError, KeyError):
            built = None
        if (matches[0].get("triggerType") != "DATE_BASED" or built is None
                or any(task_args.get(key) is not None for key in ("trigger_json", "steps_json", "approval_plan_json"))):
            missing_fields = []
            if isinstance(plan, dict):
                missing_fields.extend("reminder_plan_json." + key for key in ("timezone", "reminders") if key not in plan)
                entries = plan.get("reminders")
                if isinstance(entries, list):
                    for index, item in enumerate(entries):
                        if isinstance(item, dict):
                            missing_fields.extend(f"reminder_plan_json.reminders[{index}].{key}"
                                for key in ("timing", "channel", "actors", "title", "content") if key not in item)
            return {**error_result("workflow_reminder_plan_invalid"), "data": {
                "missing_fields": missing_fields, "hint": hint,
                "available_date_fields": [field.get("key") for field in
                    (matches[0].get("triggerConfig") or {}).get("dateFields", []) if isinstance(field, dict)]}}
        if not isinstance(task_args.get("request_intent_english"), str) or not task_args["request_intent_english"].strip():
            return {**error_result("workflow_request_intent_english_required"), "data": {"hint": hint}}
        trigger, steps = built
        task_args = {**task_args, "trigger_json": trigger, "steps_json": steps}
    emit_progress(key="agent.processing.checking_workflow_syntax")
    raw_trigger = task_args.get("trigger_json")
    try:
        trigger = json.loads(raw_trigger) if isinstance(raw_trigger, str) and raw_trigger else raw_trigger
    except ValueError:
        return {
            **error_result("workflow_trigger_invalid_json"),
            "data": {"hint": "trigger_json must be one complete JSON object; regenerate and serialize it."},
        }
    trigger_type = matches[0].get("triggerType", "EVENT")
    if trigger_type == "DATE_BASED":
        trigger = _normalize_reminder_trigger(trigger, event_key)
        if not _valid_reminder_trigger(trigger, matches[0], event_key):
            date_fields = (matches[0].get("triggerConfig") or {}).get("dateFields") or []
            available_fields = [field.get("key") for field in date_fields if isinstance(field, dict)]
            hint = ("Use trigger_json {type:'DATE_BASED',config:{triggerDefinitionKey:'" + event_key +
                    "',dateFieldKey:<exact event date field key>,operator:'ON',offsetValue:0,"
                    "offsetUnit:'DAYS',timezone:<IANA timezone>}}. "
                    "Copy dateFieldKey from available_date_fields; do not invent expiry_date. "
                    "The trigger is ON the anchor date; BEFORE/AFTER belongs to each STEP's triggerTiming.")
            return {**error_result("workflow_reminder_trigger_invalid"),
                    "data": {"hint": hint, "available_date_fields": available_fields}}
    elif trigger is not None:
        # Event workflows identify their trigger through event_key. The editor
        # export omits an explicit EVENT object, which models may still supply.
        if not isinstance(trigger, dict) or trigger.get("type") != "EVENT" or any(
            trigger.get(key) not in (None, event_key)
            for key in ("eventKey", "triggerDefinitionKey")
        ) or set(trigger) - {"type", "eventKey", "triggerDefinitionKey"}:
            return {**error_result("workflow_trigger_unsupported"), "data": {
                "hint": "For an EVENT workflow, omit trigger_json and use the exact selected event_key. "
                        "Do not put date config, timezone, dateFieldKey or offsets on an EVENT trigger. "
                        "For a conditional approval plan, use only the complete approval_plan_json and omit steps_json."}}
        trigger = None
    raw_steps = task_args.get("steps_json")
    raw_plan = task_args.get("approval_plan_json")
    if raw_plan is not None:
        hint = _APPROVAL_PLAN_REPAIR_HINT
        if raw_steps is not None or trigger_type == "DATE_BASED":
            return {**error_result("workflow_approval_plan_invalid"), "data": {"hint": hint}}
        try:
            plan = json.loads(raw_plan) if isinstance(raw_plan, str) else raw_plan
        except ValueError:
            plan = None
        # Recover a mechanically split transport without inventing any choice.
        # Models sometimes place condition/approvals beside the plan object.
        # Conflicting or extra plan keys still fail closed below.
        if isinstance(plan, dict) and set(plan) <= _APPROVAL_PLAN_KEYS:
            plan = dict(plan)
            for key in sorted(_APPROVAL_PLAN_KEYS):
                if key not in task_args:
                    continue
                value = task_args[key]
                if key == "approvals" and isinstance(value, str):
                    try:
                        value = json.loads(value)
                    except ValueError:
                        value = None
                if key in plan and plan[key] != value:
                    plan = None
                    break
                plan[key] = value
        steps = _conditional_approval_steps(plan)
        if steps is None:
            invalid_actor_levels = [index for index, item in enumerate(plan.get("approvals", []))
                if isinstance(item, dict) and (not isinstance(item.get("actor"), str) or not item["actor"].strip())
            ] if isinstance(plan, dict) and isinstance(plan.get("approvals"), list) else []
            if invalid_actor_levels:
                hint += (" One or more approval actors are missing, null or not strings. "
                         "Repair each indicated zero-based level with its exact live catalog actor key; "
                         "a label does not assign an actor. Keep the compact plan.")
            return {**error_result("workflow_approval_plan_invalid"), "data": {
                "hint": hint, **({"invalid_actor_levels": invalid_actor_levels} if invalid_actor_levels else {})}}
    else:
        try:
            steps = json.loads(raw_steps) if isinstance(raw_steps, str) else raw_steps
        except ValueError as exc:
            return {
                **error_result("workflow_steps_invalid_json"),
                "data": {"hint": f"steps_json is malformed at line {exc.lineno}, column {exc.colno}; regenerate and serialize the entire steps array."},
            }
    if not isinstance(steps, list):
        return {
            **error_result("workflow_steps_invalid_json"),
            "data": {"hint": "steps_json must be one complete JSON array (or a structured array), not a partial string or object."},
        }
    if trigger_type == "DATE_BASED":
        steps = [_normalize_notification_step(step) for step in steps]
    if isinstance(steps, list):
        for step in steps:
            if not isinstance(step, dict):
                continue
            if "-id" in step:
                if "id" in step:
                    hint = "Each node needs one id field; remove the conflicting -id field."
                    return {**error_result("workflow_steps_invalid"), "hint": hint, "data": {"hint": hint}}
                step["id"] = step.pop("-id")
            if step.get("type") is None:
                has_tasks = isinstance(step.get("tasks"), list)
                has_transitions = isinstance(step.get("transitions"), list)
                if has_tasks != has_transitions:
                    step["type"] = "STEP" if has_tasks else "GATEWAY"
            if step.get("type") == "STEP":
                tasks = step.get("tasks")
                if isinstance(tasks, list) and len(tasks) == 1 and isinstance(tasks[0], dict):
                    task = tasks[0]
                    if task.get("type") == "APPROVAL_TASK" and task.get("label") is None:
                        task["label"] = step.get("label")
            elif step.get("type") == "GATEWAY":
                # WES accepts this display tag, but the editor's import/export
                # format omits it and rejects drafts that lose fields.
                step.pop("tag", None)
                # Gateway routing lives in its true/false transitions. WES may
                # accept a top-level target, but the editor cannot round-trip it.
                step.pop("targetStepId", None)
                transitions = step.get("transitions")
                if isinstance(transitions, list):
                    for transition in transitions:
                        if isinstance(transition, dict):
                            transition.pop("id", None)
    if trigger_type == "DATE_BASED" and original_request_text:
        # A valid generated timezone must not silently replace an invalid or
        # different timezone explicitly chosen by the human user.
        timezone_pattern = (
            r"(?:timezone|time zone|m\u00fai gi\u1edd|mui gio)\s*(?:is\s+|to\s+|[:=]\s*)?"
            r"([A-Za-z_+-]+/[A-Za-z0-9_+./-]+)"
            r"|\b((?:Africa|America|Antarctica|Arctic|Asia|Atlantic|Australia|Europe|Indian|Pacific|Etc)"
            r"/[A-Za-z0-9_+./-]+)"
        )
        requested_zones = [match.group(1) or match.group(2) for match in re.finditer(
            timezone_pattern, original_request_text, re.IGNORECASE)]
        if requested_zones:
            requested_zone = requested_zones[-1].rstrip(".")
            try:
                ZoneInfo(requested_zone)
            except (KeyError, ValueError, ZoneInfoNotFoundError):
                return _clarification_result("workflow_timezone_invalid", "timezone",
                    "Ask for a valid IANA timezone; do not replace the user's timezone with a default.", resolve_first=False)
            if trigger["config"]["timezone"] != requested_zone:
                return {**error_result("workflow_timezone_request_mismatch"), "data": {
                    "required_timezone": requested_zone,
                    "hint": "Repair the draft using required_timezone from the human request; do not ask for reconfirmation.",
                }}
    intent_english = task_args.get("request_intent_english")
    if intent_english is not None and (not isinstance(intent_english, str) or not intent_english.strip()):
        return error_result("workflow_request_intent_english_invalid")
    if any(isinstance(text, str) and any(ord(char) > 127 and char.isalpha() for char in text)
           for text in (request_text, original_request_text)):
        if not isinstance(intent_english, str) or not intent_english.strip():
            return error_result("workflow_request_intent_english_required")
    if isinstance(intent_english, str) and intent_english.strip():
        request_text = intent_english.strip()
        source_comparisons = requested_comparisons(original_request_text or "")
        translated_comparisons = requested_comparisons(request_text)
        if condition_revision and not _correction_applied(*condition_revision, translated_comparisons):
            return {**error_result("workflow_request_graph_mismatch"), "data": {
                "hint": "Apply the latest explicit condition correction in the complete English intent and graph; preserve the unchanged approval levels and branch outcome."}}
        # "change days to < 8" names no field; its operator and value must still appear.
        missing_comparisons = {comparison for comparison in source_comparisons
                               if not stated_in(comparison, translated_comparisons)}
        # An explicitly stated complement may be rendered as "otherwise".
        # This preserves the same two outcomes without forcing redundant prose.
        missing_comparisons = {comparison for comparison in missing_comparisons
            if (comparison[0], OPPOSITE_OPERATOR[comparison[1]], comparison[2])
            not in source_comparisons.intersection(translated_comparisons)}
        if (original_request_text and trigger_type != "DATE_BASED"
                and context.request_headers.get("x-agent-workflow-continuation") != "true"
                and missing_comparisons):
            return {**error_result("workflow_request_graph_mismatch"), "data": {
                "hint": "The English intent dropped or changed an explicit original comparison. "
                        "Preserve every original field, operator and value. If a field is unavailable "
                        "in the event catalog, explain manual configuration instead of dropping it."}}
    leave_type_value = None
    leave_type_excluded = False
    leave_type_names: set[str] = set()
    condition_request = re.split(r"\b(?:otherwise|else)\b", request_text, maxsplit=1, flags=re.IGNORECASE)[0] \
        if isinstance(request_text, str) else ""
    graph_steps = steps if isinstance(steps, list) else []
    graph_values = [match.group(1) or match.group(2) for step in graph_steps if isinstance(step, dict)
                    for transition in (step.get("transitions") if isinstance(step.get("transitions"), list) else [])
                    if isinstance(transition, dict)
                    for match in re.finditer(
                        r"\bleave_type\s*(?:==|!=)\s*(?:'([^']*)'|\"([^\"]*)\")",
                        str(transition.get("condition") or ""),
                    )]
    condition_comparisons = requested_comparisons(condition_request)
    type_words = re.findall(r"\b([A-Za-z][\w-]*)\s+leave\b", condition_request, re.IGNORECASE)
    has_type_candidate = any(word.lower() not in _NOT_LEAVE_TYPE_WORDS | {"a", "employee", "for", "if", "leave", "the", "when"}
                             for word in type_words)
    has_named_comparison = any(field == "leave_type" and not _is_uuid(value)
                               for field, _, value in condition_comparisons)
    named_subject = any(match.group(1).lower() not in _NOT_LEAVE_TYPE_WORDS | {"leave"}
                        for match in re.finditer(
                            r"\b(?:auto[- ]?approv\w*|when|for|if)\s+([A-Za-z][\w-]*)\s+(?:requests?|is requested)\b",
                            condition_request, re.IGNORECASE,
                        ))
    explicit_uuid_comparisons = {value for field, _, value in condition_comparisons
                                 if field == "leave_type" and _is_uuid(value)}
    exact_uuid_request = bool(explicit_uuid_comparisons) and set(graph_values) == explicit_uuid_comparisons \
        and not has_type_candidate and not has_named_comparison
    mentions_leave_type = has_type_candidate or has_named_comparison or named_subject or bool(graph_values)
    resolve_leave_type = event_key == "time_off.created" and isinstance(request_text, str) \
        and mentions_leave_type and not exact_uuid_request
    if resolve_leave_type:
        if http_client is None:
            return error_result("workflow_leave_type_options_unavailable")
        try:
            options = await _leave_type_options(app_id, event_key, context, http_client)
        except Exception:
            return error_result("workflow_leave_type_options_unavailable")
        if options is None:
            return error_result("workflow_leave_type_options_unavailable")
        leave_type_value, has_named_type = _match_leave_type(condition_request, options)
        if leave_type_value is None and (has_named_type or has_type_candidate or has_named_comparison or named_subject):
            return _clarification_result("workflow_leave_type_option_missing_or_ambiguous", "leave_type")
        if leave_type_value is None and graph_values:
            if not all(_is_uuid(value) for value in graph_values):
                return _clarification_result("workflow_leave_type_option_missing_or_ambiguous", "leave_type")
            if not any(field == "leave_type" for field, _, _ in condition_comparisons):
                return error_result("workflow_request_graph_mismatch")
        if leave_type_value is not None and isinstance(steps, list):
            leave_type_names = {option["name"] for option in options if option["value"] == leave_type_value}
            selected_names = {name.casefold() for name in leave_type_names}
            leave_type_excluded = any(re.search(
                r"\b(?:except|other than|not)\s+" + re.escape(name) + r"\b",
                condition_request, re.IGNORECASE,
            ) for name in selected_names)
            if any(value.casefold() not in selected_names and value != leave_type_value for value in graph_values):
                return error_result("workflow_request_graph_mismatch")
            for step in steps:
                if isinstance(step, dict) and step.get("type") == "GATEWAY":
                    for transition in (step.get("transitions") if isinstance(step.get("transitions"), list) else []):
                        if isinstance(transition, dict) and isinstance(transition.get("condition"), str):
                            transition["condition"] = re.sub(
                                r"(\bleave_type\s*(?:==|!=)\s*)(?:'[^']*'|\"[^\"]*\")",
                                lambda match: match.group(1) + "'" + leave_type_value + "'",
                                transition["condition"],
                            )
    allowed_groups = matches[0].get("allowedTaskGroups")
    if not isinstance(allowed_groups, list):
        allowed_groups = []
    try:
        steps_valid = _valid_steps(steps, allowed_groups, matches[0].get("conditionFields") or [])
    except (KeyError, TypeError, ValueError):
        steps_valid = False
    if not steps_valid:
        hint = _step_validation_hint(steps, allowed_groups, matches[0].get("conditionFields") or [])
        return {
            **error_result("workflow_steps_invalid"),
            "hint": hint,
            "data": {"hint": hint},
        }
    if trigger_type == "DATE_BASED" and not _valid_reminder_steps(steps):
        hint = ("Keep each reminder as STEP with stepExecutionMode:'SERIAL', targetStepId, "
                "triggerTiming:{operator:'BEFORE'|'AFTER',value:<positive integer>,unit:'DAYS'|'WEEKS'|'MONTHS'} "
                "or triggerTiming:{operator:'ON'}. Each task requires id, type, actors and nested config. "
                "EMAIL_NOTIFICATION_TASK config requires type, nonempty emailSubject and content; "
                "IN_APP_NOTIFICATION_TASK config requires type, nonempty title and content. "
                "Do not use timing, message, body, subject or recipients in place of these fields. "
                "Preserve all requested recipients, channels and times; regenerate the complete steps_json.")
        return {**error_result("workflow_reminder_steps_invalid"), "data": {"hint": hint}}
    if trigger_type != "DATE_BASED" and any(step.get("triggerTiming") is not None for step in steps):
        return error_result("workflow_step_timing_unsupported")
    description = str(task_args.get("description") or "").strip()
    if not _description_matches_steps(description, steps):
        return error_result("workflow_description_graph_mismatch")
    request_matches = (not isinstance(request_text, str)
                       or (_reminder_request_matches_steps(request_text, steps) if trigger_type == "DATE_BASED"
                           else _request_matches_steps(request_text, steps, leave_type_value,
                                                      leave_type_excluded, leave_type_names)))
    if not request_matches:
        hint = ("Rebuild the graph from workflow_request_text. Match each stated condition and branch outcome, "
                "keep each requested human approval level in its own linked STEP, and include automatic approval "
                "only on the requested branch.")
        gateway_hint = _gateway_intent_hint(request_text, steps) if isinstance(intent_english, str) else None
        if gateway_hint:
            hint = gateway_hint
        elif original_request_text and not isinstance(intent_english, str):
            hint = ("The original wording could not be matched directly. Include args.request_intent_english "
                    "at TOP LEVEL: a faithful English rendering of the whole human request, including every "
                    "condition, comparison, branch and ordered recipient/approver. Keep the complete compact "
                    "plan and each requested human approval level in its own linked STEP. "
                    "Do not switch to handwritten steps or add an EVENT trigger. Do not drop unavailable "
                    "fields: explain manual configuration if the requested field is unsupported.")
        return {
            **error_result("workflow_request_graph_mismatch"),
            "hint": hint,
            "data": {"hint": hint},
        }
    group_error = await _validate_approval_actors(
        steps, context, http_client, request_text if isinstance(request_text, str) else None,
        original_request_text,
    )
    if group_error:
        hints = {
            "workflow_reminder_source_mismatch": (
                "The latest bare recipient answer fills only the missing actor. The graph changed an earlier "
                "requested time or notification channel. Restore timing and channel from the original human "
                "request (EMAIL for email, IN_APP for in-app) and keep each requested offset. Repair the complete "
                "reminder_plan_json; do not ask the user to repeat the chosen recipient."
            ),
            "workflow_reminder_intent_mismatch": (
                "The original human wording already assigns this recipient. Repair your English intent "
                "and supply actors from the live catalog for every chosen recipient. State every time/channel/recipient explicitly, for example 'email <group> 7 days before' "
                "or 'in-app notify <group> 3 days before'. Do not ask the user to choose again."
            ),
            "workflow_approver_group_request_mismatch": (
                "The selected groups or their order do not match the human request. "
                "Resolve each exact requested approver against the live catalog and preserve its linked level; "
                "do not copy example roles or substitute deputy/assistant groups."
            ),
            "workflow_reminder_recipient_unrequested": (
                "Do not retry this draft. Ask which exact recipient or group should receive each reminder. "
                "Include a Suggested prompt in the user's language: preserve the original request and add "
                "an explicit recipient placeholder for every reminder. A short answer is enough to continue."
            ),
        }
        hint = hints.get(group_error)
        if group_error == "workflow_approver_group_missing_or_ambiguous":
            return _clarification_result(group_error, "approver_group")
        if group_error == "workflow_reminder_recipient_unrequested":
            return _clarification_result(group_error, "reminder_recipient", hint, resolve_first=False)
        return {**error_result(group_error), **({"hint": hint, "data": {"hint": hint}} if hint else {})}
    # Check source timing after recipient clarification so a missing user
    # choice remains a clarification, rather than an endless graph repair.
    if (trigger_type == "DATE_BASED" and original_request_text
            and context.request_headers.get("x-agent-workflow-continuation") != "true"
            and re.search(r"\b\d+\s+(?:day|week|month)s?\s+(?:before|after)\b|" + _ON_REMINDER_TIME,
                          original_request_text, re.I)
            and not _reminder_request_matches_steps(original_request_text, steps)):
        return {**error_result("workflow_request_graph_mismatch"), "data": {
            "hint": "Preserve every reminder, channel and timing from the original human request. "
                    "A model restatement cannot remove a reminder; do not open a partial draft."}}
    preflight = {
        "workflowName": name,
        "description": description,
        "appId": app_id,
        "eventKey": event_key,
        "status": "INACTIVE",
        "steps": steps,
        **({"trigger": trigger} if trigger is not None else {}),
    }
    emit_progress(key="agent.processing.validating_workflow")
    validation_error = await _server_preflight(preflight, context, http_client)
    if validation_error:
        return validation_error
    return ok_result({
        "action": "workflow_setup",
        "content": {
            "version": 1,
            "workflowName": name,
            "description": description,
            "appId": app_id,
            "eventKey": event_key,
            "status": "INACTIVE",
            "steps": steps,
            **({"trigger": trigger} if trigger is not None else {}),
        },
    })

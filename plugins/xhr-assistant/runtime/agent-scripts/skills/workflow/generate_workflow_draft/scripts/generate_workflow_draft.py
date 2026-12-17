from pathlib import Path
import sys


REPO_ROOT = Path(__file__).resolve().parents[4]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.shared.task_args_cli import CLI_STR
from src.shared.skill_wrapper import run_skill_entry


if __name__ == "__main__":
    run_skill_entry(
        "src.application.workflow.generate_workflow_draft",
        [
            {"flag": "--name", "dest": "name", "type": CLI_STR},
            {"flag": "--description", "dest": "description", "type": CLI_STR},
            {"flag": "--app-id", "dest": "app_id", "type": CLI_STR},
            {"flag": "--event-key", "dest": "event_key", "type": CLI_STR},
            {"flag": "--steps-json", "dest": "steps_json", "type": CLI_STR},
            {"flag": "--approval-plan-json", "dest": "approval_plan_json", "type": CLI_STR},
            # Mechanical recovery for a plan split across structured args.
            {"flag": "--condition", "dest": "condition", "type": CLI_STR},
            {"flag": "--approvals", "dest": "approvals", "type": CLI_STR},
            {"flag": "--otherwise", "dest": "otherwise", "type": CLI_STR},
            {"flag": "--then", "dest": "then", "type": CLI_STR},
            {"flag": "--reminder-plan-json", "dest": "reminder_plan_json", "type": CLI_STR},
            # Compatibility: preserve a supplied timezone misplaced outside the plan.
            {"flag": "--timezone", "dest": "timezone", "type": CLI_STR},
            {"flag": "--trigger-json", "dest": "trigger_json", "type": CLI_STR},
            {"flag": "--request-intent-english", "dest": "request_intent_english", "type": CLI_STR},
            # Accepted for compatibility with model-generated CLI calls. The
            # validator reads the original request from trusted client context.
            {"flag": "--workflow-request-text", "dest": "workflow_request_text", "type": CLI_STR},
        ],
        injected_task_args=globals().get("TASK_ARGS"),
    )

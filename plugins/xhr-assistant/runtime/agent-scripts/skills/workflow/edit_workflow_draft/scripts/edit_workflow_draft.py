from pathlib import Path
import sys


REPO_ROOT = Path(__file__).resolve().parents[4]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.shared.task_args_cli import CLI_STR
from src.shared.skill_wrapper import run_skill_entry


if __name__ == "__main__":
    run_skill_entry(
        "src.application.workflow.edit_workflow_draft",
        [
            {"flag": "--action", "dest": "action", "type": CLI_STR},
            {"flag": "--workflow-id", "dest": "workflow_id", "type": CLI_STR},
            {"flag": "--workflow-name", "dest": "workflow_name", "type": CLI_STR},
            {"flag": "--base-updated-at", "dest": "base_updated_at", "type": CLI_STR},
            {"flag": "--name", "dest": "name", "type": CLI_STR},
            {"flag": "--description", "dest": "description", "type": CLI_STR},
            {"flag": "--steps-json", "dest": "steps_json", "type": CLI_STR},
        ],
        injected_task_args=globals().get("TASK_ARGS"),
    )

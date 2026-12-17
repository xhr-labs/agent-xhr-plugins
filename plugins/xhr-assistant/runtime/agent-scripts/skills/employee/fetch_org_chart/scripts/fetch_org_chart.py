from src.shared.skill_wrapper import run_skill_entry
from src.shared.task_args_cli import CLI_BOOL


if __name__ == "__main__":
    run_skill_entry(
        "src.application.employee.fetch_org_chart",
        [
            {"flag": "--mine", "dest": "mine", "type": CLI_BOOL},
        ],
        injected_task_args=globals().get("TASK_ARGS"),
    )

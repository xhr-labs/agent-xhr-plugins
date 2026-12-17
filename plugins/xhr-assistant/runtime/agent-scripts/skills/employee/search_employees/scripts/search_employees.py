from src.shared.task_args_cli import CLI_BOOL, CLI_STR
from src.shared.skill_wrapper import run_skill_entry


if __name__ == "__main__":
    run_skill_entry(
        "src.application.employee.search_employees",
        [
            {"flag": "--name", "dest": "name", "type": CLI_STR},
            {"flag": "--mine", "dest": "mine", "type": CLI_BOOL},
        ],
        injected_task_args=globals().get("TASK_ARGS"),
    )

"""Запуск сценария SDK, доступного из интеграционных тестов менеджера."""

import subprocess
from pathlib import Path


def run_guarded_demo(sdk_checkout: Path, python: str, workflow: str) -> None:
    runner = sdk_checkout / "tools/check_demo_workflows.py"
    if not runner.is_file():
        raise FileNotFoundError(
            "Отсутствует tools/check_demo_workflows.py в рабочей копии SDK"
        )
    # В родительский pytest возвращается только краткий итог. Ответы хранятся у SDK.
    result = subprocess.run(
        [
            python,
            str(runner),
            "--workflow",
            workflow,
            "--allow-live-write",
            "--allow-audit-residue",
            "--with-manager",
        ],
        cwd=sdk_checkout,
        check=False,
    )
    if result.returncode:
        raise RuntimeError(f"Демосценарий {workflow} завершился кодом {result.returncode}")

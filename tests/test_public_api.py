from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import gmail94

PROJECT_ROOT = Path(__file__).resolve().parents[1]
EXAMPLE_FILE = PROJECT_ROOT / "examples" / "otp_flow.py"
INTEGRATION_FILE = PROJECT_ROOT / "tests" / "integration" / "test_live_api.py"
README_FILE = PROJECT_ROOT / "README.md"

EXPECTED_EXPORTS = {
    "Gmail94Client",
    "RetryConfig",
    "PollingConfig",
    "Profile",
    "Service",
    "OTPOrder",
    "OTPResult",
    "Gmail94Error",
    "Gmail94ValidationError",
    "Gmail94ConnectionError",
    "Gmail94APIError",
    "Gmail94ResponseError",
    "Gmail94OTPTimeoutError",
}


def test_expected_symbols_are_the_complete_public_api() -> None:
    assert set(gmail94.__all__) == EXPECTED_EXPORTS
    assert all(hasattr(gmail94, name) for name in EXPECTED_EXPORTS)


def test_package_includes_py_typed_marker() -> None:
    package_directory = Path(gmail94.__file__).resolve().parent
    assert (package_directory / "py.typed").is_file()


def test_runnable_example_compiles() -> None:
    source = EXAMPLE_FILE.read_text(encoding="utf-8")
    compile(source, str(EXAMPLE_FILE), "exec")


def test_readme_python_examples_compile() -> None:
    readme = README_FILE.read_text(encoding="utf-8")
    blocks = re.findall(r"```python\n(.*?)```", readme, flags=re.DOTALL)
    assert blocks, "README must contain at least one Python example"
    for index, block in enumerate(blocks):
        compile(block, f"{README_FILE}#python-{index}", "exec")


def test_integration_test_is_skipped_without_opt_in() -> None:
    environment = os.environ.copy()
    environment.pop("GMAIL94_RUN_INTEGRATION", None)
    environment.pop("GMAIL94_TOKEN", None)
    environment["PYTHONPATH"] = str(PROJECT_ROOT / "src")

    result = subprocess.run(
        [sys.executable, "-m", "pytest", str(INTEGRATION_FILE), "-q"],
        cwd=PROJECT_ROOT,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert "1 skipped" in result.stdout


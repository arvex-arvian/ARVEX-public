"""#1851: `scripts/hq_jobs.py` was split into hq_jobs_redact.py and hq_jobs_rows.py. HQ's serve.py loads it by path."""

import subprocess
import sys
from pathlib import Path

import pytest

import scripts.hq_jobs as jobs

SCRIPTS = Path(__file__).parent.parent / "scripts"

# Every name hq_jobs.py defined before the split, because serve.py, the office dashboard and tests use or patch them.
OLD_NAMES = """
BLOCKED CACHE_LOGS CACHE_S COUNTS_QUERY DB_TIMEOUT_S FEED FINISHED Feed GITEA_API GITEA_DB HIDDEN HQ_HOST JOBS_QUERY
LINE_CHARS LIST_ROWS LOG_BYTES LOG_CACHE_S LOG_LINES LOG_TIMEOUT_S NAME_CHARS NoSuchJob NotStarted ORIGINS OWNER
QUERY_ROWS QUEUED
RAW_LINE_CHARS REPO RUNNING TOKEN_FILE _ADD_MASK _ANSI _CONTROL _FLAG _HEX _KEY_VALUE _KNOWN_SHAPES _LOG_PATH _LONG_RUN
_MATRIX _MATRIX_NUMBER _NoRedirect _OFFICE_TITLE _OPENER _PEM_BEGIN _PEM_END _PLAIN_VALUES _PR_TITLE _SCHEME
_SECRET_WORD _SEPARATOR _STAMP _UNFINISHED_ARGS _UNFINISHED_FROM _UNFINISHED_WHERE _URL_LOGIN _USER_FLAG _VALUE
_WHOLE_VALUE _WORD _cut_raw _hide_key_value _hide_run _hide_scheme _looks_random _number _part _payload _short_time
_wants allowed_request hide_private_keys job_label job_ref log_lines read_job_counts read_job_rows read_job_status
read_log redact_line redact_lines respond shape_job shape_jobs split_lines
""".split()


@pytest.mark.parametrize("name", OLD_NAMES)
def test_every_old_name_is_still_on_hq_jobs(name: str) -> None:
    assert hasattr(jobs, name)


@pytest.mark.parametrize("path", sorted(SCRIPTS.glob("hq_jobs*.py")), ids=lambda p: p.name)
def test_hq_jobs_files_stay_small(path: Path) -> None:
    assert len(path.read_text(encoding="utf-8").splitlines()) < 200


def test_loads_by_path_with_no_package_like_serve_py(tmp_path: Path) -> None:
    code = (
        "import importlib.util, sys\n"
        "spec = importlib.util.spec_from_file_location('hq_jobs', sys.argv[1])\n"
        "module = importlib.util.module_from_spec(spec)\n"
        "spec.loader.exec_module(module)\n"
        "print(all(callable(getattr(module, n)) for n in ('respond', 'redact_line', 'read_job_counts')))\n"
    )
    done = subprocess.run([sys.executable, "-I", "-c", code, str(SCRIPTS / "hq_jobs.py")], cwd=tmp_path,
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "True"

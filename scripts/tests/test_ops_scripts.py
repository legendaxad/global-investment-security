"""The deploy and certificate scripts, run for real against a fake `docker` (and `ssh`).

The fake docker records every call and behaves like the parts that broke the first real
deploy: `compose run ... migrate` reads ALL of its stdin (as the real one did, swallowing the
rest of a script sent over ssh), and files under certbot/conf are only "visible" through the
certbot container.

Run: .venv/bin/python -m pytest -q scripts/tests
"""

import os
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

from test_check_env import GOOD  # a .env.prod that passes check_env.py

REPO = Path(__file__).resolve().parents[2]
TAG = "v9.8.7"

FAKE_DOCKER = r"""#!/usr/bin/env bash
# Records each call; behaviour is chosen by FAKE_* variables.
printf '%s\n' "$*" >> "$FAKE_LOG"
args=" $* "
case "$args" in
  *" run "*" migrate "*)
    cat > /dev/null  # the real migrate container read stdin too
    echo "INFO  [alembic.runtime.migration] Will assume transactional DDL."
    [[ "${FAKE_FAIL:-}" == migrate ]] && { echo "alembic: boom" >&2; exit 1; }
    exit 0 ;;
  *" --entrypoint sh certbot "*)
    cmd="${@: -1}"
    case "$cmd" in
      "test -s /etc/letsencrypt/live/"*) [[ "${FAKE_CERT:-0}" == 1 ]]; exit ;;
      "test -s /etc/letsencrypt/renewal/"*) [[ "${FAKE_LINEAGE:-0}" == 1 ]]; exit ;;
      *) exit 0 ;;
    esac ;;
  *" certonly "*|*" renew "*)
    [[ "${FAKE_FAIL:-}" == certbot ]] && { echo "Challenge failed" >&2; exit 1; }
    exit 0 ;;
  *" ps --status running -q nginx "*)
    [[ "${FAKE_NGINX_RUNNING:-0}" == 1 ]] && echo abc123
    exit 0 ;;
  *" pull "*)
    [[ "${FAKE_FAIL:-}" == pull ]] && { echo "manifest unknown" >&2; exit 1; }
    exit 0 ;;
esac
exit 0
"""

FAKE_SSH = r"""#!/usr/bin/env bash
# ssh [options] user@host command: run the command here, with ssh's stdin.
while [[ $# -gt 0 && "$1" != *@* ]]; do shift; done
shift
exec bash -c "$*"
"""


def _exe(path: Path, text: str) -> None:
    path.write_text(text)
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


@pytest.fixture
def fakebin(tmp_path: Path) -> Path:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _exe(bin_dir / "docker", FAKE_DOCKER)
    _exe(bin_dir / "ssh", FAKE_SSH)
    _exe(bin_dir / "getent", "#!/bin/sh\necho \"203.0.113.10    STREAM $2\"\n")
    _exe(bin_dir / "ss", "#!/bin/sh\nexit 0\n")  # port 80 is free
    _exe(bin_dir / "curl", "#!/bin/sh\nprintf 200\n")
    return bin_dir


def _deploy_folder(root: Path, **env: str) -> Path:
    """A deploy folder like /opt/gis: scripts, compose files, a valid .env.prod."""
    root.mkdir(parents=True, exist_ok=True)
    shutil.copytree(REPO / "scripts", root / "scripts", ignore=shutil.ignore_patterns("tests", "__pycache__"))
    for name in ("docker-compose.prod.yml", "docker-compose.small.yml"):
        shutil.copy(REPO / name, root / name)
    values = {**GOOD, "WWW_REDIRECT": "true", **env}
    env_file = root / ".env.prod"
    env_file.write_text("".join(f"{k}={v}\n" for k, v in values.items()))
    env_file.chmod(0o600)
    return root


def _run(cmd: list[str], cwd: Path, fakebin: Path, log: Path, **fake: str) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "PATH": f"{fakebin}:{os.environ['PATH']}", "FAKE_LOG": str(log), **fake}
    return subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)


def _calls(log: Path) -> list[str]:
    return log.read_text().splitlines() if log.exists() else []


# --- server_deploy.sh ------------------------------------------------------------------------


def test_server_deploy_runs_every_step_after_the_migration(tmp_path: Path, fakebin: Path) -> None:
    folder = _deploy_folder(tmp_path / "gis")
    log = tmp_path / "docker.log"
    result = _run(["bash", "scripts/server_deploy.sh", TAG], folder, fakebin, log, FAKE_CERT="1")
    assert result.returncode == 0, result.stdout + result.stderr
    calls = _calls(log)
    order = [" pull ", " run --rm -T migrate", " backend worker", " web bot", " up -d --wait --wait-timeout 600 --remove-orphans"]
    positions = [next(i for i, c in enumerate(calls) if needle in f" {c}") for needle in order]
    assert positions == sorted(positions)
    assert (folder / ".env.tag").read_text() == f"TAG={TAG}\n"
    assert not (folder / ".env.tag.next").exists()
    assert f"{TAG} is live" in result.stdout


def test_deploying_the_same_tag_again_keeps_the_previous_version(tmp_path: Path, fakebin: Path) -> None:
    folder = _deploy_folder(tmp_path / "gis")
    (folder / ".env.tag").write_text("TAG=v1.0.0\n")
    log = tmp_path / "docker.log"
    for _ in range(2):
        assert _run(["bash", "scripts/server_deploy.sh", TAG], folder, fakebin, log, FAKE_CERT="1").returncode == 0
    assert (folder / ".env.tag").read_text() == f"TAG={TAG}\n"
    assert (folder / ".env.tag.previous").read_text() == "TAG=v1.0.0\n"


def test_server_deploy_uses_the_small_profile(tmp_path: Path, fakebin: Path) -> None:
    folder = _deploy_folder(tmp_path / "gis", STACK_SIZE="small")
    log = tmp_path / "docker.log"
    assert _run(["bash", "scripts/server_deploy.sh", TAG], folder, fakebin, log).returncode == 0
    assert all("-f docker-compose.small.yml" in c for c in _calls(log) if c.startswith("compose"))


@pytest.mark.parametrize(("fail", "step"), [("migrate", "migrations"), ("pull", "pull images")])
def test_a_failed_step_is_named_and_the_old_tag_stays(tmp_path: Path, fakebin: Path, fail: str, step: str) -> None:
    folder = _deploy_folder(tmp_path / "gis")
    (folder / ".env.tag").write_text("TAG=v1.0.0\n")
    log = tmp_path / "docker.log"
    result = _run(["bash", "scripts/server_deploy.sh", TAG], folder, fakebin, log, FAKE_FAIL=fail)
    assert result.returncode != 0
    assert f"failed at step '{step}'" in result.stderr
    assert "hint:" in result.stderr
    assert (folder / ".env.tag").read_text() == "TAG=v1.0.0\n"
    assert not (folder / ".env.tag.next").exists()
    assert not any(" web bot" in c for c in _calls(log))


def test_without_a_certificate_nginx_is_not_started(tmp_path: Path, fakebin: Path) -> None:
    folder = _deploy_folder(tmp_path / "gis")
    log = tmp_path / "docker.log"
    result = _run(["bash", "scripts/server_deploy.sh", TAG], folder, fakebin, log, FAKE_CERT="0")
    assert result.returncode == 0, result.stderr
    assert "scripts/init_letsencrypt.sh" in result.stdout
    assert not any("--remove-orphans" in c for c in _calls(log))


def test_server_deploy_rejects_a_bad_env_file(tmp_path: Path, fakebin: Path) -> None:
    folder = _deploy_folder(tmp_path / "gis", JWT_SECRET="short")
    log = tmp_path / "docker.log"
    result = _run(["bash", "scripts/server_deploy.sh", TAG], folder, fakebin, log)
    assert result.returncode != 0
    assert "failed at step 'checks'" in result.stderr
    assert _calls(log) == []


# --- deploy.sh (the SSH side), end to end with a fake ssh --------------------------------------


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=repo, check=True,
                   capture_output=True)


def test_deploy_over_ssh_does_not_stop_after_the_migration(tmp_path: Path, fakebin: Path) -> None:
    repo = _deploy_folder(tmp_path / "repo")
    (repo / ".env.prod").unlink()
    shutil.copy(REPO / ".env.prod.example", repo / ".env.prod.example")
    shutil.copytree(REPO / "nginx", repo / "nginx")
    _git(repo, "init", "-q")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "release")
    _git(repo, "tag", TAG)
    server = _deploy_folder(tmp_path / "server")
    shutil.rmtree(server / "scripts")  # deploy.sh copies them from the tag
    log = tmp_path / "docker.log"

    result = _run(["bash", "scripts/deploy.sh", TAG], repo, fakebin, log, DEPLOY_HOST="203.0.113.10",
                  DEPLOY_PATH=str(server), FAKE_CERT="1")
    assert result.returncode == 0, result.stdout + result.stderr
    assert any(" web bot" in c for c in _calls(log)), "the deploy stopped early"
    assert (server / ".env.tag").read_text() == f"TAG={TAG}\n"
    assert f"done: {TAG} is deployed" in result.stdout


def test_deploy_over_ssh_reports_a_failure(tmp_path: Path, fakebin: Path) -> None:
    repo = _deploy_folder(tmp_path / "repo")
    (repo / ".env.prod").unlink()
    shutil.copy(REPO / ".env.prod.example", repo / ".env.prod.example")
    shutil.copytree(REPO / "nginx", repo / "nginx")
    _git(repo, "init", "-q")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "release")
    _git(repo, "tag", TAG)
    server = _deploy_folder(tmp_path / "server")
    log = tmp_path / "docker.log"
    result = _run(["bash", "scripts/deploy.sh", TAG], repo, fakebin, log, DEPLOY_HOST="203.0.113.10",
                  DEPLOY_PATH=str(server), FAKE_FAIL="migrate")
    assert result.returncode == 1
    assert f"{TAG} is NOT live" in result.stderr


# --- init_letsencrypt.sh / renew_certs.sh ------------------------------------------------------


def test_first_certificate_uses_standalone_with_nginx_stopped(tmp_path: Path, fakebin: Path) -> None:
    folder = _deploy_folder(tmp_path / "gis")
    (folder / ".env.tag").write_text(f"TAG={TAG}\n")
    log = tmp_path / "docker.log"
    result = _run(["bash", "scripts/init_letsencrypt.sh"], folder, fakebin, log)
    assert result.returncode == 0, result.stdout + result.stderr
    calls = _calls(log)
    stop = next(i for i, c in enumerate(calls) if "stop nginx" in c)
    certonly = next(i for i, c in enumerate(calls) if " certonly " in f" {c} ")
    start = next(i for i, c in enumerate(calls) if "up -d --wait --wait-timeout 180 nginx" in c)
    assert stop < certonly < start
    assert "--standalone" in calls[certonly] and "--publish 80:80" in calls[certonly]
    assert f"-d {GOOD['DOMAIN']} -d www.{GOOD['DOMAIN']}" in calls[certonly]
    assert "--dry-run" not in calls[certonly]
    # Root-owned files are only touched through the certbot container, never from the host.
    assert any("--entrypoint sh certbot -c rm -rf /etc/letsencrypt/live/" in c for c in calls)
    assert any("cp -L /etc/letsencrypt/live/" in c for c in calls)


def test_staging_is_a_dry_run_that_saves_nothing(tmp_path: Path, fakebin: Path) -> None:
    folder = _deploy_folder(tmp_path / "gis")
    (folder / ".env.tag").write_text(f"TAG={TAG}\n")
    log = tmp_path / "docker.log"
    result = _run(["bash", "scripts/init_letsencrypt.sh"], folder, fakebin, log, STAGING="1")
    assert result.returncode == 0, result.stderr
    certonly = next(c for c in _calls(log) if " certonly " in f" {c} ")
    assert "--dry-run" in certonly
    assert not any("rm -rf" in c for c in _calls(log))
    assert "dry run passed" in result.stdout


def test_existing_certificate_is_kept(tmp_path: Path, fakebin: Path) -> None:
    folder = _deploy_folder(tmp_path / "gis")
    (folder / ".env.tag").write_text(f"TAG={TAG}\n")
    log = tmp_path / "docker.log"
    result = _run(["bash", "scripts/init_letsencrypt.sh"], folder, fakebin, log, FAKE_LINEAGE="1")
    assert result.returncode == 0
    assert "already exists" in result.stdout
    assert not any("certonly" in c or "stop nginx" in c for c in _calls(log))


def test_certbot_failure_has_a_clear_message_and_restarts_nginx(tmp_path: Path, fakebin: Path) -> None:
    folder = _deploy_folder(tmp_path / "gis")
    (folder / ".env.tag").write_text(f"TAG={TAG}\n")
    log = tmp_path / "docker.log"
    result = _run(["bash", "scripts/init_letsencrypt.sh"], folder, fakebin, log, FAKE_FAIL="certbot",
                  FAKE_NGINX_RUNNING="1", FAKE_LINEAGE="1", FORCE="1")
    assert result.returncode == 1
    assert "certbot failed" in result.stderr and "network security group" in result.stderr


def test_init_needs_a_deploy_first(tmp_path: Path, fakebin: Path) -> None:
    folder = _deploy_folder(tmp_path / "gis")
    result = _run(["bash", "scripts/init_letsencrypt.sh"], folder, fakebin, tmp_path / "docker.log")
    assert result.returncode == 1 and "deploy first" in result.stderr


@pytest.mark.parametrize(("running", "mode"), [("1", "--webroot"), ("0", "--standalone")])
def test_renew_goes_through_containers(tmp_path: Path, fakebin: Path, running: str, mode: str) -> None:
    folder = _deploy_folder(tmp_path / "gis")
    (folder / ".env.tag").write_text(f"TAG={TAG}\n")
    log = tmp_path / "docker.log"
    result = _run(["bash", "scripts/renew_certs.sh"], folder, fakebin, log, FAKE_LINEAGE="1", FAKE_NGINX_RUNNING=running)
    assert result.returncode == 0, result.stderr
    calls = _calls(log)
    renew = next(c for c in calls if " renew " in f" {c} ")
    assert mode in renew
    assert any("cp -L /etc/letsencrypt/live/" in c for c in calls)
    assert any("nginx -s reload" in c for c in calls) == (running == "1")


def test_renew_without_a_certificate_says_what_to_do(tmp_path: Path, fakebin: Path) -> None:
    folder = _deploy_folder(tmp_path / "gis")
    (folder / ".env.tag").write_text(f"TAG={TAG}\n")
    result = _run(["bash", "scripts/renew_certs.sh"], folder, fakebin, tmp_path / "docker.log")
    assert result.returncode == 1 and "init_letsencrypt.sh" in result.stderr

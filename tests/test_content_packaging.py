"""Public editorial data must ship, while server credentials stay outside builds."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_docker_copies_versioned_editorial_data():
    dockerfile = (ROOT / 'Dockerfile').read_text()
    assert 'COPY data data' in dockerfile.splitlines()


def test_build_context_excludes_environment_secrets():
    ignored = (ROOT / '.dockerignore').read_text().splitlines()
    assert '.env' in ignored
    assert '.env.*' in ignored

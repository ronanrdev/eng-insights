import base64
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from eng_insights.git import GitError, git_env, redact, run_git


def _b64(token: str) -> str:
    return base64.b64encode(f"x-access-token:{token}".encode()).decode()


def test_git_env_without_token_has_no_auth_config():
    env = git_env(None, base_env={"PATH": "/usr/bin"})
    assert env["GIT_TERMINAL_PROMPT"] == "0"
    assert env["PATH"] == "/usr/bin"
    assert not any(key.startswith("GIT_CONFIG_") for key in env)


def test_git_env_with_token_sets_header_through_environment():
    env = git_env("tok123", base_env={})
    assert env["GIT_CONFIG_COUNT"] == "1"
    assert env["GIT_CONFIG_KEY_0"] == "http.https://github.com/.extraHeader"
    assert env["GIT_CONFIG_VALUE_0"] == f"Authorization: Basic {_b64('tok123')}"
    assert env["GIT_TERMINAL_PROMPT"] == "0"


@pytest.mark.parametrize(
    ("url", "sent"),
    [
        ("https://github.com/acme/widgets.git", True),
        ("http://github.com/acme/widgets.git", False),
        ("https://example.com/acme/widgets.git", False),
        ("https://github.com.example.com/acme/widgets.git", False),
    ],
)
def test_git_applies_the_token_only_to_github(tmp_path, url, sent):
    result = subprocess.run(
        ["git", "config", "--get-urlmatch", "http.extraHeader", url],
        cwd=tmp_path, env=git_env("tok123"), capture_output=True, text=True, check=False,
    )  # fmt: skip
    assert (_b64("tok123") in result.stdout) is sent


def test_other_hosts_never_receive_the_token(tmp_path):
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append(dict(self.headers))
            self.send_error(404)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with pytest.raises(GitError):
            run_git(["ls-remote", f"http://127.0.0.1:{server.server_port}/a/b.git"], token="tok123")
    finally:
        server.shutdown()
        server.server_close()
    assert seen
    assert not any("Authorization" in headers for headers in seen)


def test_git_env_does_not_mutate_base_env():
    base = {"A": "1"}
    git_env("tok", base_env=base)
    assert base == {"A": "1"}


def test_git_env_empty_base_env_is_used_as_is_not_replaced_by_os_environ(monkeypatch):
    # An empty mapping is a valid base environment. It must not fall back to os.environ
    # just because it is "falsy": only base_env=None means "use os.environ".
    monkeypatch.setenv("EI_MARKER", "should-not-leak")
    assert git_env(None, base_env={}) == {"GIT_TERMINAL_PROMPT": "0"}
    assert set(git_env("tok", base_env={})) == {
        "GIT_TERMINAL_PROMPT",
        "GIT_CONFIG_COUNT",
        "GIT_CONFIG_KEY_0",
        "GIT_CONFIG_VALUE_0",
    }


def test_git_env_defaults_to_os_environ(monkeypatch):
    monkeypatch.setenv("EI_MARKER", "yes")
    assert git_env(None)["EI_MARKER"] == "yes"


def test_redact_replaces_token_and_base64_form():
    text = f"url=https://x:SECRET@h/r header={_b64('SECRET')} end"
    out = redact(text, "SECRET")
    assert "SECRET" not in out
    assert _b64("SECRET") not in out
    assert out.count("***") == 2


def test_redact_without_token_returns_text_unchanged():
    assert redact("hello", None) == "hello"
    assert redact("hello", "") == "hello"


def test_run_git_returns_stdout(tmp_path):
    run_git(["init", "-b", "main"], cwd=tmp_path)
    out = run_git(["rev-parse", "--is-inside-work-tree"], cwd=tmp_path)
    assert out.strip() == "true"


def test_run_git_failure_raises_giterror(tmp_path):
    with pytest.raises(GitError) as exc:
        run_git(["rev-parse", "HEAD"], cwd=tmp_path)
    assert exc.value.returncode != 0
    assert "rev-parse HEAD" in str(exc.value)


def test_run_git_error_message_never_contains_token(tmp_path):
    with pytest.raises(GitError) as exc:
        run_git(["clone", "/nonexistent/SECRETTOKEN", str(tmp_path / "d")], token="SECRETTOKEN")
    assert "SECRETTOKEN" not in str(exc.value)
    assert "***" in str(exc.value)

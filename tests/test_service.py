"""The systemd-service installer CLI. Only the pure pieces (unit rendering, .env
parsing, the --print path) are exercised here; the suite never touches systemd."""

from pathlib import Path

from app import service


def test_render_system_unit_runs_as_user_and_boots():
    unit = service.render_unit(
        "Recall", Path("/opt/recall"), Path("/opt/recall/run.sh"), "system", "deploy"
    )
    assert "Description=Recall dictation assistant" in unit
    assert "User=deploy" in unit
    assert "WorkingDirectory=/opt/recall" in unit
    assert "ExecStart=/opt/recall/run.sh" in unit
    assert "WantedBy=multi-user.target" in unit


def test_render_user_unit_has_no_user_line():
    unit = service.render_unit(
        "Recall", Path("/home/x/recall"), Path("/home/x/recall/run.sh"), "user", "x"
    )
    assert "User=" not in unit
    assert "WantedBy=default.target" in unit


def test_load_env_file_ignores_comments_and_strips_quotes(tmp_path):
    env = tmp_path / ".env"
    env.write_text(
        "# a comment\n"
        "\n"
        'APP_NAME="Recall"\n'
        "RP_ID=recall.example.ts.net\n"
        "NOT A PAIR\n"
    )
    key = "RECALL_TEST_RP_ID"
    env.write_text(env.read_text().replace("RP_ID=", f"{key}="))
    try:
        service._load_env_file(env)
        assert __import__("os").environ[key] == "recall.example.ts.net"
    finally:
        __import__("os").environ.pop(key, None)


def test_install_print_writes_nothing(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(service, "ENV_FILE", tmp_path / "nonexistent.env")
    rc = service.main(["install", "--print"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "[Unit]" in out and "ExecStart=" in out
    # --print installs nothing.
    assert not (tmp_path / "recall.service").exists()

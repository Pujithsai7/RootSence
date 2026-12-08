from rootsense import cli


def test_cli_approve_flow(make_deps, alert, tmp_path, monkeypatch, capsys):
    deps, _, runner = make_deps()
    monkeypatch.setattr(cli.Deps, "from_settings", classmethod(lambda cls, s: deps))
    monkeypatch.setattr(cli, "get_settings", lambda: deps.settings)
    answers = iter(["y", "looks right"])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    path = tmp_path / "alert.json"
    path.write_text(alert.model_dump_json())

    assert cli.run(path, "alice", auto_yes=False) == 0
    out = capsys.readouterr().out
    assert "APPROVAL REQUIRED" in out and "restart_service" in out
    assert runner.ran == [("restart_service", {})]
    assert len(list((tmp_path / "reports").glob("inc-*.md"))) == 1

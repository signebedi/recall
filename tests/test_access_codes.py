"""Access codes: the db helpers and the admin CLI."""

from app import admin, db


# --- db layer ----------------------------------------------------------------

def test_create_access_code_shape(client):
    code = db.create_access_code()
    assert len(code) == 6
    assert all(ch in db.ACCESS_CODE_ALPHABET for ch in code)
    row = db.get_access_code(code)
    assert row["used_at"] is None
    assert row["disabled_at"] is None


def test_codes_are_unique(client):
    codes = {db.create_access_code() for _ in range(50)}
    assert len(codes) == 50


def test_use_access_code_is_one_time(client):
    code = db.create_access_code()
    assert db.access_code_is_usable(code)
    assert db.use_access_code(code, "user-1")
    assert not db.access_code_is_usable(code)
    assert not db.use_access_code(code, "user-2")
    row = db.get_access_code(code)
    assert row["used_by"] == "user-1"


def test_disable_access_code(client):
    code = db.create_access_code()
    assert db.disable_access_code(code)
    assert not db.access_code_is_usable(code)
    assert not db.use_access_code(code, "user-1")
    # Disabling twice, or disabling a used or unknown code, reports failure.
    assert not db.disable_access_code(code)
    used = db.create_access_code()
    db.use_access_code(used, "user-1")
    assert not db.disable_access_code(used)
    assert not db.disable_access_code("NOSUCH")


# --- admin CLI -----------------------------------------------------------------

def test_cli_create_prints_a_working_code(client, capsys):
    assert admin.main(["create"]) == 0
    code = capsys.readouterr().out.splitlines()[0].strip()
    assert db.access_code_is_usable(code)


def test_cli_disable(client, capsys):
    code = db.create_access_code()
    assert admin.main(["disable", code.lower()]) == 0
    assert "disabled" in capsys.readouterr().out
    assert not db.access_code_is_usable(code)

    # Already disabled, used, and unknown codes exit nonzero.
    assert admin.main(["disable", code]) == 1
    used = db.create_access_code()
    db.use_access_code(used, "user-1")
    assert admin.main(["disable", used]) == 1
    assert "already used" in capsys.readouterr().err
    assert admin.main(["disable", "NOSUCH"]) == 1


def test_cli_list_shows_status(client, capsys):
    unused = db.create_access_code()
    used = db.create_access_code()
    db.use_access_code(used, "user-1")
    disabled = db.create_access_code()
    db.disable_access_code(disabled)

    assert admin.main(["list"]) == 0
    out = capsys.readouterr().out
    for code, status in ((unused, "unused"), (used, "used"), (disabled, "disabled")):
        line = next(l for l in out.splitlines() if l.startswith(code))
        assert status in line

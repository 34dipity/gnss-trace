bin := home_directory() / ".local/bin"
data := env("XDG_DATA_HOME", home_directory() / ".local/share")
app := data / "gnss-trace"

default:
    @just --list

lint:
    ruff check .
    ruff format --check .
    desktop-file-validate local.gnss.Trace.desktop

typecheck:
    uv venv --python /usr/bin/python3 --system-site-packages --allow-existing .venv
    uv sync --locked --python /usr/bin/python3 --no-install-package pygobject --no-install-package pycairo
    .venv/bin/mypy gnss_trace.py gnss tests

test:
    timeout 60s dbus-run-session --config-file=tests/session.conf -- xvfb-run -a /usr/bin/python3 -m tests.check

check: lint typecheck test
    uv audit --locked
    gitleaks dir --no-banner --redact .

run:
    /usr/bin/python3 gnss_trace.py

install:
    install -d "{{ bin }}" "{{ app }}/gnss"
    install -m 644 gnss/*.py gnss/style.css gnss/trace.svg "{{ app }}/gnss/"
    install -m 755 gnss_trace.py "{{ app }}/gnss_trace.py"
    test "$(readlink "{{ bin }}/gnss-trace")" = "{{ app }}/gnss_trace.py" || ln -sT "{{ app }}/gnss_trace.py" "{{ bin }}/gnss-trace"
    desktop-file-install --dir="{{ data }}/applications" --set-key=Exec --set-value='"{{ bin }}/gnss-trace"' --set-icon="{{ app }}/gnss/trace.svg" local.gnss.Trace.desktop
    desktop-file-validate "{{ data }}/applications/local.gnss.Trace.desktop"

live:
    GIO_USE_VFS=local GSETTINGS_BACKEND=memory NO_AT_BRIDGE=1 dbus-run-session --config-file=tests/session.conf -- xvfb-run -a /usr/bin/python3 -m tests.live

bin := home_directory() / ".local/bin"
data := env("XDG_DATA_HOME", home_directory() / ".local/share")
app := data / "gnss-trace"
archive := app / "maps/japan-20260806.pmtiles"
digest := "ee42e18b87cf01458f25885ad92873baec31e2fe0c141b0857e7ba47e0dfafd3"
python := "docker.io/library/python:3.12.16-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2"

default:
    @just --list

_lint-sources:
    arbitre --no-online --strict-exit .github/workflows/*.yml
    /usr/bin/python3 -m unittest tests.repository
    ruff check .
    ruff format --check .

[linux]
lint: _lint-sources
    desktop-file-validate local.gnss.Trace.desktop

[macos]
lint: _lint-sources

setup:
    uv venv --python /usr/bin/python3 --system-site-packages --allow-existing .venv
    uv sync --locked --python /usr/bin/python3 --no-install-package pygobject --no-install-package pycairo

typecheck: setup
    .venv/bin/mypy gnss_trace.py gnss tests verification/*.py

test: setup
    timeout 60s dbus-run-session --config-file=tests/session.conf -- xvfb-run -a .venv/bin/python3 -m tests.check

_audit:
    uv audit --locked
    gitleaks dir --no-banner --redact .

[linux]
check: lint typecheck test _audit
    .venv/bin/python3 -m verification.mutations --check

[macos]
check: lint _audit

run: setup
    .venv/bin/python3 gnss_trace.py

verify: check prove mutate

mutate *args: setup
    unshare --user --map-current-user --net -- dbus-run-session --config-file=tests/session.conf -- xvfb-run -a .venv/bin/python3 -m verification.mutations {{ args }}

offline: setup
    printf '%s  %s\n' {{ digest }} "{{ archive }}" | sha256sum --check
    GIO_USE_VFS=local GSETTINGS_BACKEND=memory GTK_IM_MODULE=gtk-im-context-simple NO_AT_BRIDGE=1 unshare --user --map-current-user --net -- dbus-run-session --config-file=tests/session.conf -- xvfb-run -a -s '-screen 0 1440x2600x24' .venv/bin/python3 -m tests.offline

prove:
    docker run --rm --init --cpus=2 --memory=2g --memory-swap=2g --pids-limit=256 --mount "type=bind,src={{ justfile_directory() }},dst=/work,readonly" --workdir /work {{ python }} timeout 180s sh -ec 'python -m venv /tmp/proof && /tmp/proof/bin/python -m pip install -q --disable-pip-version-check --no-cache-dir --no-deps --only-binary=:all: --require-hashes -r verification/requirements.txt && /tmp/proof/bin/python -B -m verification.prove'

install-map file:
    printf '%s  %s\n' {{ digest }} {{ quote(file) }} | sha256sum --check
    install -d -m 700 "{{ app }}/maps"
    install -m 600 {{ quote(file) }} "{{ archive }}.part"
    printf '%s  %s\n' {{ digest }} "{{ archive }}.part" | sha256sum --check
    mv -T "{{ archive }}.part" "{{ archive }}"

install:
    install -d "{{ bin }}" "{{ app }}/gnss"
    uv export --locked --no-dev --no-emit-project --quiet --output-file "{{ app }}/requirements.txt"
    uv pip install --python /usr/bin/python3 --target "{{ app }}" --require-hashes --no-deps --only-binary :all: -r "{{ app }}/requirements.txt"
    install -m 644 gnss/*.py gnss/style.css gnss/trace.svg "{{ app }}/gnss/"
    install -m 755 gnss_trace.py "{{ app }}/gnss_trace.py"
    test "$(readlink "{{ bin }}/gnss-trace")" = "{{ app }}/gnss_trace.py" || ln -sT "{{ app }}/gnss_trace.py" "{{ bin }}/gnss-trace"
    desktop-file-install --dir="{{ data }}/applications" --set-key=Exec --set-value='"{{ bin }}/gnss-trace"' --set-icon="{{ app }}/gnss/trace.svg" local.gnss.Trace.desktop
    desktop-file-validate "{{ data }}/applications/local.gnss.Trace.desktop"

live: setup
    GIO_USE_VFS=local GSETTINGS_BACKEND=memory NO_AT_BRIDGE=1 dbus-run-session --config-file=tests/session.conf -- xvfb-run -a .venv/bin/python3 -m tests.live

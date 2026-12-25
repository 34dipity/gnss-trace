# `GNSS Trace`

View satellite signals, map tracks offline, and compare clocks on Linux with a Drogger DG-PRO1S.

## Installation

```sh
# On Linux Mint 22 or Ubuntu 24.04, install mise from https://mise.jdx.dev/getting-started.html
sudo apt install bluez desktop-file-utils gir1.2-gtk-3.0 git librsvg2-common python3-gi python3-gi-cairo tzdata
git clone https://github.com/34dipity/gnss-trace.git
cd gnss-trace
mise trust
mise install
mise x -- just install
```

## Usage

```sh
"$HOME/.local/bin/gnss-trace" --demo
```

## Documentation

[Read the documentation](docs/README.md).

## License

Licensed under the [Apache License, Version 2.0](LICENSE-APACHE) or the [Massachusetts Institute of Technology (MIT) license](LICENSE-MIT), at your option.

Contributions use both licenses unless you state other terms.

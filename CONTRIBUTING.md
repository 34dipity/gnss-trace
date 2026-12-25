# Contributing to `GNSS Trace`

## Report a problem

Try the [demo](README.md#usage) and describe what you did, what you expected, and what you saw.
Name your Linux distribution and say whether you used the demo or a receiver.
Include the commit shown by `git rev-parse HEAD`.
For a security concern, [report it privately](SECURITY.md).

Keep real tracks, receiver messages, and map archives outside the checkout.
Coordinates, timestamps, device names, and Bluetooth addresses can identify people or places.
Use simulated positions in tests and screenshots.
Before committing, review the staged changes with `git diff --cached`.

## Check a change

Follow the [installation instructions](README.md#installation) on Linux Mint 22 or Ubuntu 24.04.
You can skip the last installation command to work from the checkout.
Install the test dependencies and run the same checks as the pull request.

```sh
sudo apt install dbus-daemon fonts-dejavu-core xauth xvfb
mise x -- just check
```

The tests use a virtual display and a private desktop session.
They need neither a map nor a receiver.
On macOS the same command runs the lint, the dependency audit, and the search for secrets, and the pull request runs the rest on Linux.
The [verification guide](docs/README.md#development) covers proofs, mutation testing, and tests that need a map or receiver.

## Propose a change

Link the issue, explain the change, and describe how you checked it.
Include a regression test for a fix.
[Sign your commits](https://docs.github.com/en/authentication/managing-commit-signature-verification/signing-commits) and use a [Conventional Commit](https://www.conventionalcommits.org/en/v1.0.0/) title for the pull request.
The project uses the title for the squash commit.

## Prepare a release

Maintainers check the release candidate with `mise x -- just verify`.
Run the [map and receiver tests](docs/README.md#development) on the same commit.
After approval, create a [draft release](https://docs.github.com/en/code-security/concepts/supply-chain-security/immutable-releases).
Attach all verified files, checksums, and test results before publishing the draft once.
If a published file needs a correction, use a separate version and tag.

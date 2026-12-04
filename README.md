# arm64-check

[![CI](https://github.com/isumitjha/arm64-check/actions/workflows/ci.yml/badge.svg)](https://github.com/isumitjha/arm64-check/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

On an Apple Silicon Mac, anything without arm64 code runs through Rosetta: slower, and gone once Rosetta is retired. `arm64-check` tells you which binaries those are. It reads the Mach-O or ELF header directly, so it never runs the file and does not depend on `file(1)`.

## Install

Requires Python 3.13+. No third-party dependencies.

```sh
uv tool install git+https://github.com/isumitjha/arm64-check
```

## Usage

Pass file paths, directories or command names. As in a shell, a name with a `/` in it is a path and anything else is looked up on `PATH`, so use `./tool` for a file in the current folder:

```console
$ arm64-check ls node /usr/local/bin/terraform
/bin/ls: x86_64, arm64e
/opt/homebrew/bin/node: arm64
/usr/local/bin/terraform: x86_64  (no arm64)
$ echo $?
1
```

| Exit code | Meaning |
| --------- | ------- |
| 0 | Every binary contains arm64 or arm64e code |
| 1 | At least one binary has no arm64 code (or no x86_64 code, with `--universal`) |
| 2 | A file was missing, unreadable, or not a binary |

A universal binary passes when any of its slices is arm64.

### Scanning a directory

Give a directory, such as an app bundle, to check every binary inside it. Files that are not binaries are skipped, and a directory with no binaries at all is reported as an error. Linked files are checked (Homebrew's `bin` folder is all links), but linked folders are never entered, so a scan cannot loop.

```console
$ arm64-check /Applications/Example.app
/Applications/Example.app/Contents/Frameworks/libold.dylib: x86_64  (no arm64)
/Applications/Example.app/Contents/MacOS/Example: x86_64, arm64
```

### JSON output

For scripts and CI, `--json` prints one JSON array with an object per file. Files that could not be inspected are in the array too, so nothing is printed outside it, and the exit codes are the same as in text mode.

```console
$ arm64-check --json /usr/local/bin/terraform
[
  {
    "path": "/usr/local/bin/terraform",
    "architectures": [
      "x86_64"
    ],
    "arm64": false,
    "error": null
  }
]
```

- `path`: the file that was checked; a command name is replaced by where it was found on `PATH`.
- `architectures`: the architectures in the file; empty when there is an error.
- `arm64`: `true` when any of them is `arm64` or `arm64e`; `null` when there is an error.
- `error`: why the file could not be inspected, otherwise `null`.

```sh
arm64-check --json /Applications/Example.app | jq -r '.[] | select(.arm64 == false) | .path'
arm64-check --json /usr/local/bin | jq -r '.[] | select(.error) | "\(.path): \(.error)"'
```

### Universal builds

If you ship universal binaries, `--universal` also requires x86_64 code, so a build that lost its Intel slice fails as well. Point it at the whole app bundle or release folder; it needs no Xcode tools, so it also runs on Linux CI machines:

```console
$ arm64-check --universal dist/Example.app
dist/Example.app/Contents/Frameworks/libnew.dylib: arm64  (no x86_64)
dist/Example.app/Contents/MacOS/Example: x86_64, arm64
$ echo $?
1
```

With `--json` the objects are the same as without `--universal`; only the exit code changes. To list the files without x86_64 code:

```sh
arm64-check --universal --json dist/Example.app | jq -r '.[] | select(.architectures | index("x86_64") | not) | .path'
```

## How it works

`arm64-check` reads at most the first 4 KiB of each file and decodes:

- thin Mach-O headers, 32- and 64-bit, either byte order;
- universal ("fat") headers, including the 64-bit variant, telling them apart from Java class files, which share the same magic number;
- ELF headers (`e_machine`), so it also works on Linux binaries and containers.

Recognised architectures: `arm64`, `arm64e`, `arm64_32`, `x86_64`, `i386`, `arm`, `ppc`, `ppc64` and `riscv`. Anything else is shown by its numeric CPU type.

Non-printable characters in file names are shown as `?`, so a crafted name cannot send escape sequences to the terminal.

## Development

```sh
uv sync
uv run ruff check . && uv run ruff format --check . && uv run ty check
uv run pytest
```

See [CONTRIBUTING.md](CONTRIBUTING.md) and [CHANGELOG.md](CHANGELOG.md).

## Roadmap

- Report the minimum macOS version from `LC_BUILD_VERSION`

## License

[MIT](LICENSE)

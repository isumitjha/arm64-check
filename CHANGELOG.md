# Changelog

Notable changes to this project. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.2.0]

### Added

- Directories are scanned recursively for binaries; linked files are checked, linked folders are never entered.
- `--json` prints the results as a JSON array, including files that could not be inspected.
- `--universal` also requires x86_64 code, to check universal builds.

## [0.1.0]

### Added

- Report the CPU architectures of Mach-O (thin and universal) and ELF binaries by reading their headers; files are never executed.
- Accept file paths or command names looked up on `PATH`.
- Exit codes for scripts: 0 when every binary has arm64 code, 1 when one does not, 2 when a file cannot be inspected.
- Non-printable characters in file names are shown as `?`, so a name cannot send escape sequences to the terminal.

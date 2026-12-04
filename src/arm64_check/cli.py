"""Check whether binaries contain native arm64 code, by reading their headers."""

import argparse
import json
import os
import shutil
import struct
import sys
from collections.abc import Iterator
from importlib.metadata import version
from pathlib import Path

HEADER_BYTES = 4096

# <mach/machine.h>
CPU_ARCH_ABI64 = 0x01000000
CPU_SUBTYPE_MASK = 0xFF000000
CPU_SUBTYPE_PTRAUTH_ABI = 0x80000000
MACHO_CPUS = {
    7: "i386",
    7 | CPU_ARCH_ABI64: "x86_64",
    12: "arm",
    12 | CPU_ARCH_ABI64: "arm64",
    12 | 0x02000000: "arm64_32",
    18: "ppc",
    18 | CPU_ARCH_ABI64: "ppc64",
}
# <elf.h> e_machine
ELF_MACHINES = {3: "i386", 40: "arm", 62: "x86_64", 183: "arm64", 243: "riscv"}
NATIVE = {"arm64", "arm64e"}


class NotABinary(ValueError):
    pass


def macho_arch(cputype: int, cpusubtype: int) -> str:
    name = MACHO_CPUS.get(cputype, f"cpu {cputype:#x}")
    # arm64e is subtype 2; newer arm64e variants carry only the pointer-auth ABI flag.
    if name == "arm64" and (
        cpusubtype & ~CPU_SUBTYPE_MASK == 2 or cpusubtype & CPU_SUBTYPE_PTRAUTH_ABI
    ):
        return "arm64e"
    return name


def architectures(header: bytes) -> list[str]:
    """Architectures in a Mach-O (thin or universal) or ELF header."""
    magic = header[:4]
    if magic in (b"\xca\xfe\xba\xbe", b"\xca\xfe\xba\xbf") and len(header) >= 8:
        (count,) = struct.unpack_from(">I", header, 4)
        # Java class files share the universal magic; their "count" is a version number >= 45.
        if 0 < count < 20:
            size = 20 if magic[3] == 0xBE else 32
            if len(header) < 8 + count * size:
                raise NotABinary("truncated universal header")
            slices = (struct.unpack_from(">II", header, 8 + i * size) for i in range(count))
            return list(dict.fromkeys(macho_arch(*cpu) for cpu in slices))
    for order in ("<", ">"):
        if len(header) >= 12 and struct.unpack_from(order + "I", header)[0] in (
            0xFEEDFACE,
            0xFEEDFACF,
        ):
            return [macho_arch(*struct.unpack_from(order + "II", header, 4))]
    if magic == b"\x7fELF" and len(header) >= 20:
        order = "<" if header[5] == 1 else ">"
        (machine,) = struct.unpack_from(order + "H", header, 18)
        return [ELF_MACHINES.get(machine, f"machine {machine}")]
    raise NotABinary("not a Mach-O or ELF binary")


def resolve(name: str) -> Path | None:
    """Like a shell: a name containing a slash is a path, anything else is a command on PATH."""
    if "/" in name:
        return Path(name)
    found = shutil.which(name)
    return Path(found) if found else None


def printable(text: str) -> str:
    """Replace control characters, so a file name cannot write escape codes to the terminal."""
    return "".join(char if char.isprintable() else "?" for char in text)


def failure(path: str, reason: str) -> dict:
    return {"path": path, "architectures": [], "arm64": None, "error": reason}


def inspect(label: str, path: Path | None, skip_other_files: bool = False) -> Iterator[dict]:
    """Yield the architectures of one file, or why it could not be inspected.

    With `skip_other_files`, files that are not binaries yield nothing instead of an error.
    """
    try:
        if path is None:
            raise NotABinary("no such file or command")
        if not path.is_file():
            raise NotABinary("not a regular file")
        with path.open("rb") as binary:
            archs = architectures(binary.read(HEADER_BYTES))
    except NotABinary as exc:
        if not skip_other_files:
            yield failure(label, str(exc))
        return
    except OSError as exc:
        yield failure(label, exc.strerror or str(exc))
        return
    yield {
        "path": str(path),
        "architectures": archs,
        "arm64": not NATIVE.isdisjoint(archs),
        "error": None,
    }


def scan(directory: Path) -> Iterator[dict]:
    """Inspect every binary under `directory` and skip other files.

    Linked folders are never entered, so a scan cannot loop; linked files are checked.
    """
    found, unreadable = False, []
    for root, dirs, files in os.walk(directory, onerror=unreadable.append):
        dirs.sort()
        for name in sorted(files):
            path = Path(root, name)
            for result in inspect(str(path), path, skip_other_files=True):
                found = True
                yield result
    for error in unreadable:
        yield failure(str(error.filename), error.strerror or str(error))
    if not found:
        yield failure(str(directory), "no Mach-O or ELF binaries found")


def missing(result: dict, universal: bool) -> list[str]:
    """The required architectures a binary lacks: arm64, and with `universal` x86_64 too."""
    lacking = [] if result["arm64"] else ["arm64"]
    if universal and "x86_64" not in result["architectures"]:
        lacking.append("x86_64")
    return lacking


def show(result: dict, universal: bool) -> None:
    if result["error"]:
        print(f"{printable(result['path'])}: {result['error']}", file=sys.stderr)
    else:
        lacking = missing(result, universal)
        note = f"  (no {' or '.join(lacking)})" if lacking else ""
        print(f"{printable(result['path'])}: {', '.join(result['architectures'])}{note}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="arm64-check",
        description="Report the CPU architectures in each binary without running it.",
        epilog="Exit status: 0 if every binary has native arm64 code (and x86_64 code with "
        "--universal), 1 if any lacks it, 2 if a file could not be inspected.",
    )
    parser.add_argument(
        "binaries", nargs="+", metavar="PATH", help="a binary, command or directory to scan"
    )
    parser.add_argument("--json", action="store_true", help="print the results as a JSON array")
    parser.add_argument(
        "--universal", action="store_true", help="also require x86_64 code in every binary"
    )
    parser.add_argument("--version", action="version", version=version("isumitjha-arm64-check"))
    args = parser.parse_args(argv)
    results = []
    for name in args.binaries:
        path = resolve(name)
        for result in scan(path) if path and os.path.isdir(path) else inspect(name, path):
            results.append(result)
            if not args.json:
                show(result, args.universal)
    if args.json:
        print(json.dumps(results, indent=2))
    return max(
        2 if result["error"] else 1 if missing(result, args.universal) else 0 for result in results
    )


if __name__ == "__main__":
    raise SystemExit(main())

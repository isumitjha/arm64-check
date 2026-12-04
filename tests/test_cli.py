import json
import os
import struct

import pytest

from arm64_check.cli import NotABinary, architectures, main

X86_64, ARM64 = 0x01000007, 0x0100000C


def thin(cputype, subtype=0, order="<", magic=0xFEEDFACF):
    return struct.pack(order + "III", magic, cputype, subtype) + bytes(20)


def universal(*slices, wide=False):
    header = struct.pack(">II", 0xCAFEBABF if wide else 0xCAFEBABE, len(slices))
    for cputype, subtype in slices:
        if wide:
            header += struct.pack(">IIQQII", cputype, subtype, 0, 0, 14, 0)
        else:
            header += struct.pack(">IIIII", cputype, subtype, 0, 0, 14)
    return header


def elf(machine, little=True):
    order = "<" if little else ">"
    ident = b"\x7fELF" + bytes([2, 1 if little else 2]) + bytes(10)
    return ident + struct.pack(order + "HH", 2, machine)


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        (thin(ARM64), ["arm64"]),
        (thin(ARM64, 0x80000002), ["arm64e"]),
        (thin(X86_64), ["x86_64"]),
        (thin(7, magic=0xFEEDFACE), ["i386"]),
        (thin(0x12, order=">", magic=0xFEEDFACE), ["ppc"]),
        (universal((X86_64, 3), (ARM64, 0x80000002)), ["x86_64", "arm64e"]),
        (universal((X86_64, 3), (ARM64, 0), wide=True), ["x86_64", "arm64"]),
        (universal((X86_64, 3), (ARM64, 0x80000002), (ARM64, 0x8000000C)), ["x86_64", "arm64e"]),
        (elf(183), ["arm64"]),
        (elf(62), ["x86_64"]),
        (elf(21, little=False), ["machine 21"]),
    ],
)
def test_architectures(header, expected):
    assert architectures(header) == expected


@pytest.mark.parametrize(
    "header",
    [
        b"#!/bin/sh\necho hi\n",
        b"",
        # A Java class file: same magic as a universal binary, major version 52.
        b"\xca\xfe\xba\xbe\x00\x00\x00\x34" + bytes(32),
        # A universal header that claims more slices than it holds.
        struct.pack(">II", 0xCAFEBABE, 3) + bytes(20),
        # Truncated right after the magic number.
        b"\xca\xfe\xba\xbe\x00",
    ],
)
def test_rejects_non_binaries(header):
    with pytest.raises(NotABinary):
        architectures(header)


def test_exit_codes(tmp_path, capsys):
    native = tmp_path / "native"
    native.write_bytes(universal((X86_64, 3), (ARM64, 0)))
    intel = tmp_path / "intel"
    intel.write_bytes(thin(X86_64))
    script = tmp_path / "script.sh"
    script.write_text("#!/bin/sh\n")

    assert main([str(native)]) == 0
    assert main([str(native), str(intel)]) == 1
    assert main([str(intel), str(script)]) == 2
    assert main([str(tmp_path / "missing")]) == 2
    captured = capsys.readouterr()
    assert f"{intel}: x86_64  (no arm64)" in captured.out
    assert "not a Mach-O or ELF binary" in captured.err


def test_fifo_is_refused_without_blocking(tmp_path):
    fifo = tmp_path / "pipe"
    os.mkfifo(fifo)
    assert main([str(fifo)]) == 2


def test_command_names_are_looked_up_on_path_like_a_shell(tmp_path, monkeypatch, capsys):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    tool = bin_dir / "mytool"
    tool.write_bytes(thin(ARM64))
    tool.chmod(0o755)
    (tmp_path / "mytool").mkdir()  # a folder with the same name must not win
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PATH", str(bin_dir))
    assert main(["mytool"]) == 0
    assert capsys.readouterr().out.strip() == f"{tool}: arm64"
    assert main(["./mytool"]) == 2


def test_odd_names_fail_cleanly(capsys):
    assert main(["x" * 300, "/" + "y" * 300]) == 2
    assert "Traceback" not in capsys.readouterr().err


def test_control_characters_in_names_are_replaced(tmp_path, capsys):
    odd = tmp_path / "odd\x1b[2Jname"
    odd.write_bytes(thin(ARM64))
    text = tmp_path / "notes\x1b[2J.txt"
    text.write_text("hello")

    assert main([str(odd), str(text), str(tmp_path / "missing\x1b[2J")]) == 2
    captured = capsys.readouterr()
    assert "\x1b" not in captured.out + captured.err
    assert captured.out == f"{tmp_path / 'odd?[2Jname'}: arm64\n"
    assert f"{tmp_path / 'notes?[2J.txt'}: not a Mach-O or ELF binary" in captured.err

    (tmp_path / "empty\x1b[2J").mkdir()
    assert main([str(tmp_path), str(tmp_path / "empty\x1b[2J")]) == 2
    captured = capsys.readouterr()
    assert "\x1b" not in captured.out + captured.err
    assert captured.out == f"{tmp_path / 'odd?[2Jname'}: arm64\n"
    assert f"{tmp_path / 'empty?[2J'}: no Mach-O or ELF binaries found" in captured.err


def test_directory_scan_reports_binaries_and_skips_everything_else(tmp_path, capsys):
    app = tmp_path / "Example.app" / "Contents"
    (app / "MacOS").mkdir(parents=True)
    (app / "Frameworks").mkdir()
    (app / "MacOS" / "Example").write_bytes(universal((X86_64, 3), (ARM64, 0)))
    (app / "Frameworks" / "libold.dylib").write_bytes(thin(X86_64))
    (app / "Info.plist").write_text("<plist/>")
    os.mkfifo(app / "pipe")

    assert main([str(tmp_path)]) == 1
    captured = capsys.readouterr()
    assert captured.out.splitlines() == [
        f"{app / 'Frameworks' / 'libold.dylib'}: x86_64  (no arm64)",
        f"{app / 'MacOS' / 'Example'}: x86_64, arm64",
    ]
    assert captured.err == ""


def test_directory_scan_follows_file_links_but_never_enters_linked_folders(tmp_path, capsys):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "intel").write_bytes(thin(X86_64))
    tree = tmp_path / "tree"
    tree.mkdir()
    (tree / "native").write_bytes(thin(ARM64))
    (tree / "link-to-file").symlink_to(outside / "intel")
    (tree / "link-to-dir").symlink_to(outside, target_is_directory=True)
    (tree / "loop").symlink_to(tree, target_is_directory=True)

    # Linked files are checked (that is how Homebrew's bin folder works); linked folders,
    # including the loop back to `tree`, are not entered.
    assert main([str(tree)]) == 1
    assert capsys.readouterr().out.splitlines() == [
        f"{tree / 'link-to-file'}: x86_64  (no arm64)",
        f"{tree / 'native'}: arm64",
    ]


def test_directory_without_binaries_is_an_error(tmp_path, capsys):
    (tmp_path / "notes.txt").write_text("hello")
    assert main([str(tmp_path)]) == 2
    assert f"{tmp_path}: no Mach-O or ELF binaries found" in capsys.readouterr().err


def test_unreadable_directory_exits_two(tmp_path, capsys):
    locked = tmp_path / "locked"
    locked.mkdir()
    locked.chmod(0)
    try:
        if os.access(locked, os.R_OK):
            pytest.skip("running with permissions that ignore file modes")
        assert main([str(tmp_path)]) == 2
        assert "Permission denied" in capsys.readouterr().err
    finally:
        locked.chmod(0o755)


def test_json_output_lists_every_result_with_the_same_exit_code(tmp_path, capsys):
    app = tmp_path / "Example.app"
    app.mkdir()
    (app / "native").write_bytes(universal((X86_64, 3), (ARM64, 0)))
    (app / "intel").write_bytes(thin(X86_64))
    (app / "notes.txt").write_text("hello")
    (app / "odd\x1b[2Jname").write_bytes(thin(ARM64))
    script = tmp_path / "script.sh"
    script.write_text("#!/bin/sh\n")

    assert main(["--json", str(app), str(script)]) == 2
    captured = capsys.readouterr()
    assert captured.err == ""
    assert "\x1b" not in captured.out
    assert json.loads(captured.out) == [
        {"path": str(app / "intel"), "architectures": ["x86_64"], "arm64": False, "error": None},
        {
            "path": str(app / "native"),
            "architectures": ["x86_64", "arm64"],
            "arm64": True,
            "error": None,
        },
        {
            "path": str(app / "odd\x1b[2Jname"),
            "architectures": ["arm64"],
            "arm64": True,
            "error": None,
        },
        {
            "path": str(script),
            "architectures": [],
            "arm64": None,
            "error": "not a Mach-O or ELF binary",
        },
    ]


def test_json_output_reports_a_directory_without_binaries(tmp_path, capsys):
    (tmp_path / "notes.txt").write_text("hello")
    assert main(["--json", str(tmp_path)]) == 2
    assert json.loads(capsys.readouterr().out) == [
        {
            "path": str(tmp_path),
            "architectures": [],
            "arm64": None,
            "error": "no Mach-O or ELF binaries found",
        }
    ]


@pytest.mark.parametrize("names", [["native"], ["native", "intel"], ["intel", "missing"]])
def test_json_and_text_exit_codes_match(tmp_path, monkeypatch, capsys, names):
    (tmp_path / "native").write_bytes(thin(ARM64))
    (tmp_path / "intel").write_bytes(thin(X86_64))
    monkeypatch.chdir(tmp_path)
    paths = [f"./{name}" for name in names]
    assert main(["--json", *paths]) == main(paths)


def test_universal_requires_x86_64_code_as_well(tmp_path, capsys):
    build = tmp_path / "dist"
    build.mkdir()
    (build / "arm").write_bytes(thin(ARM64))
    (build / "both").write_bytes(universal((X86_64, 3), (ARM64, 0x80000002)))
    (build / "intel").write_bytes(thin(X86_64))
    (build / "ppc").write_bytes(thin(0x12, order=">", magic=0xFEEDFACE))

    assert main(["--universal", str(build / "both")]) == 0
    assert main([str(build / "arm")]) == 0  # without the flag arm64 alone passes
    capsys.readouterr()
    assert main(["--universal", str(build)]) == 1
    assert capsys.readouterr().out.splitlines() == [
        f"{build / 'arm'}: arm64  (no x86_64)",
        f"{build / 'both'}: x86_64, arm64e",
        f"{build / 'intel'}: x86_64  (no arm64)",
        f"{build / 'ppc'}: ppc  (no arm64 or x86_64)",
    ]
    assert main(["--universal", "--json", str(build / "arm")]) == 1

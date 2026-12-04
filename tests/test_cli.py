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
    assert main([str(tmp_path)]) == 2
    captured = capsys.readouterr()
    assert f"{intel}: x86_64  (no arm64)" in captured.out
    assert "not a Mach-O or ELF binary" in captured.err
    assert f"{tmp_path}: not a regular file" in captured.err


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

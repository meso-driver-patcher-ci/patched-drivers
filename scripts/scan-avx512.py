#!/usr/bin/env python3
"""List host-executable x86-64 ELF files under a directory that use AVX-512.

Prints one path per line, relative to the directory. Exit status is 0 either way.
vmlinux and the vDSO never run on the build host and are skipped.
"""

import re
import subprocess
import sys
from pathlib import Path

ET_EXEC, ET_DYN, EM_X86_64 = 2, 3, 62

AVX512 = re.compile(
    r"%zmm|%k[0-7]\b|%[xy]mm(1[6-9]|2\d|3[01])\b|\{1to\d+\}|\{[a-z-]*sae\}"
    r"|\b(vpternlog[dq]|vperm[it]2|vp?compress|vp?expand|vpro[lr]v?[dq]|vpmov[qdw][bwd]|vpmovus|vpmovs[qdw]"
    r"|vpmovm2|vpmov[bwdq]2m|k(mov|and|or|xor|xnor|not|test|ortest|shift|unpck|add)[bwdq]"
    r"|vpbroadcastm|vpconflict|vplzcnt|valign[dq]|vscalef|vrndscale|vgetexp|vgetmant|vfixupimm|vrange"
    r"|vreduce|vfpclass|vdbpsadbw|vpmadd52|vpopcnt[bwdq]|vpshufbitqmb|vpshl?dv?[wdq]|vpshrdv?[wdq]"
    r"|vp2intersect|vpmultishiftqb|vpermb|vpermw|vpsravw|vpsravq|vpsraq|vp(min|max)[su]q|vpabsq|vpmullq"
    r"|vcvt(t?pd2u?qq|t?ps2u?qq|u?qq2p[sd]|udq2p[sd]|t?p[sd]2udq|ne2ps2bf16|neps2bf16)"
    r"|v(insert|extract)[fi](32x4|32x8|64x2|64x4)|vbroadcast[fi](32x2|32x4|32x8|64x2|64x4)"
    r"|vmovdq[au](8|16|32|64)|vshuf[fi](32x4|64x2))\b"
)


def elf_kind(path):
    try:
        with open(path, "rb") as fh:
            hdr = fh.read(20)
    except OSError:
        return None
    if len(hdr) < 20 or hdr[:4] != b"\x7fELF" or hdr[4] != 2 or hdr[5] != 1:
        return None
    etype = int.from_bytes(hdr[16:18], "little")
    machine = int.from_bytes(hdr[18:20], "little")
    if machine != EM_X86_64 or etype not in (ET_EXEC, ET_DYN):
        return None
    return etype


def uses_avx512(path):
    proc = subprocess.run(["objdump", "-d", "--no-show-raw-insn", str(path)], capture_output=True, text=True)
    return any(AVX512.search(line) for line in proc.stdout.splitlines() if "\t" in line)


def main():
    root = Path(sys.argv[1])
    for path in sorted(root.rglob("*")):
        if path.is_symlink() or not path.is_file():
            continue
        rel = path.relative_to(root)
        if rel.name == "vmlinux" or "vdso" in rel.parts:
            continue
        if elf_kind(path) and uses_avx512(path):
            print(rel)


if __name__ == "__main__":
    main()

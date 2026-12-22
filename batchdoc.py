"""Build a local batch-program reference for allegro_guide from your SPB install.

axlRunBatchDBProgram(t_prog t_cmdFmt ...) needs the command line of a batch
program (artwork, dbdoctor, extracta, netrev, ...). Cadence documents those in
the help files under <cdsroot>/share/pcb/batchhelp and in each program's
-help output. This script turns that installed folder into one Markdown book,
one "## <tool>" section per help file, so allegro_guide's exact-match branch
resolves a bare tool name.

The book is written into the allegro_guide folder: CCBRIDGE_GUIDE_DIR, or
docs/local/ in this repository when the variable is unset. That folder is not
tracked; the book is a local copy of help text from your own install, for your
own use, and is not part of ccbridge.

Usage:
    python batchdoc.py [--src <batchhelp dir>] [--release <label>] [--out <file>]

Without --src the batchhelp folder of the preferred local install is used
(cadence.find, which honours CDSROOT). Point --src at another
<cdsroot>/share/pcb/batchhelp to build against a different release; the
banner records whatever you used.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import os
import sys

import cadence

HERE = os.path.dirname(os.path.abspath(__file__))
GUIDE_ENV = "CCBRIDGE_GUIDE_DIR"
GUIDE_DEFAULT = os.path.join(HERE, "docs", "local")
BOOK_NAME = "batch_programs.md"

# Programs that can overwrite or rewrite an existing design. These notes are
# ccbridge's own advice, not Cadence text; check the program's -help output
# before relying on any option named here.
DESTRUCTIVE = {
    "dbdoctor":
        "會就地改寫 design。預設會先留一份 `.orig` 備份，"
        "但有選項可以關掉備份；`-lock`、`-unlock`、`-locklevel` 會改變檔案鎖定狀態。"
        "對重要的檔案執行前先自行備份。",
    "allegro_downrev_library":
        "**沒指定輸出檔時會直接覆寫輸入檔**。一律明確指定輸出。",
    "allegro_uprev":
        "輸出檔名是選用的，**不給，就地升版**。先複製一份再跑。"
        "升版通常不可逆（舊版工具開不回去）。",
    "downrev_library":
        "同 `allegro_downrev_library`：未指定輸出時會覆寫輸入。先確認參數再跑。",
}


def guide_dir() -> str:
    return os.environ.get(GUIDE_ENV) or GUIDE_DEFAULT


def read_text(path: str) -> str:
    with io.open(path, "rb") as fh:
        raw = fh.read()
    for enc in ("utf-8", "cp950", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1", errors="replace")


def banner(release: str, entries: list[tuple[str, int, str]]) -> list[str]:
    names = " · ".join("`%s`" % n for n, _, _ in entries)
    total = sum(size for _, size, _ in entries)
    digest = hashlib.sha256(
        "".join("%s:%s" % (n, h) for n, _, h in entries).encode()
    ).hexdigest()[:16]
    return f"""\
# Allegro / APD / SIP 批次程式命令列參考（本機產生）

## batchhelp

> **這是什麼**：`axlRunBatchDBProgram(t_prog t_cmdFmt ...)` 的 `t_cmdFmt` 要放的就是這些程式的命令字串。
> 呼叫慣例與陷阱見 `allegro_cookbook(topic="batch")`。

> **來源**：本機安裝 {release} 的 `share/pcb/batchhelp`，{len(entries)} 個 `.txt`，共 {total:,} bytes，
> 由 `batchdoc.py` 整理。各節內容是安裝檔裡的說明，只供你自己查閱，不屬於 ccbridge，也不要散布。
> 每一節的 `<!-- source: ... -->` 註記該節的來源檔名與 SHA-256。索引指紋 `{digest}`。
> 換版本請用 `--src <cdsroot>/share/pcb/batchhelp --release <名稱>` 重建。

> **仍請以 `<tool> -help` 為最終依據**。本書與 `allegro_doc`、`allegro_api` 不同，
> 它描述的是 **executables，不是 `axl*` 函式**，所以沒有 `allegro_api` 那種存在性後盾。
> 說明檔的 synopsis 不一定列出下面說明的每個選項，有疑問時以實際執行結果為準。

收錄的 {len(entries)} 支（以工具名直接查詢，例如 `allegro_guide(name="extracta")`）：

{names}

自檢法：`<tool> -help`，或在 live session 裡 `axlSetVariable("wait_debug" nil)` 後觀察
Allegro 自己的 dialog 是用什麼參數 spawn 同一支程式。
""".split("\n")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--src", default=None,
                    help="batchhelp folder (default: share/pcb/batchhelp of the local install)")
    ap.add_argument("--release", default=None,
                    help="label recorded in the banner (default: the install folder name)")
    ap.add_argument("--out", default=None,
                    help=f"output file (default: {BOOK_NAME} in {GUIDE_ENV} or docs/local)")
    args = ap.parse_args(argv)

    src = args.src or cadence.find(cadence.BATCHHELP)
    if not src or not os.path.isdir(src):
        print("batchhelp directory not readable: %s" % (src or "(no local install found)"),
              file=sys.stderr)
        print("Point --src at <cdsroot>/share/pcb/batchhelp, or set CDSROOT, on a "
              "machine with an SPB install.", file=sys.stderr)
        return 1
    if args.release:
        release = args.release
    elif args.src:
        # <cdsroot>/share/pcb/batchhelp names its install; any other folder does not.
        parts = os.path.normpath(os.path.abspath(src)).split(os.sep)
        tail = [p.lower() for p in parts[-3:]]
        release = parts[-4] if len(parts) >= 4 and tail == ["share", "pcb", "batchhelp"] \
            else "unknown"
    else:
        release = cadence.release(cadence.BATCHHELP) or "unknown"
    dst = args.out or os.path.join(guide_dir(), BOOK_NAME)

    files = sorted(e for e in os.listdir(src) if e.lower().endswith(".txt"))
    entries, bodies, conflicts = [], [], []

    for entry in files:
        name = entry[:-4]
        raw = read_text(os.path.join(src, entry))
        body = raw.replace("\r\n", "\n").replace("\r", "\n").rstrip()
        # guide_index() keys on "## " / "### " prefixes and does not know about
        # code fences, so a help line starting with "##" would forge a section.
        if any(ln.startswith("##") for ln in body.split("\n")):
            conflicts.append(name)
            body = "\n".join(
                (" " + ln if ln.startswith("##") else ln) for ln in body.split("\n")
            )
        sha = hashlib.sha256(raw.encode("utf-8", "replace")).hexdigest()
        entries.append((name, len(raw), sha))

        bodies.append("## " + name)
        bodies.append("")
        bodies.append("<!-- source: %s/%s  sha256:%s -->" % (release, entry, sha[:16]))
        bodies.append("")
        if name in DESTRUCTIVE:
            bodies.append("> **☠ 破壞性**：" + DESTRUCTIVE[name])
            bodies.append("")
        bodies.append("```")
        bodies.append(body)
        bodies.append("```")
        bodies.append("")

    text = "\n".join(banner(release, entries) + bodies).rstrip() + "\n"
    os.makedirs(os.path.dirname(os.path.abspath(dst)), exist_ok=True)
    with io.open(dst, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)

    heads = [ln[3:] for ln in text.split("\n") if ln.startswith("## ")]
    dupes = sorted({h for h in heads if heads.count(h) > 1})
    print("wrote %s  (%s bytes)" % (dst, os.path.getsize(dst)))
    print("source:   %s  [%s]" % (src, release))
    print("sections: %d  (= 1 banner + %d tools)" % (len(heads), len(entries)))
    print("duplicate headings: %s" % (dupes or "none"))
    print("indented to avoid forged headings: %s" % (conflicts or "none"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

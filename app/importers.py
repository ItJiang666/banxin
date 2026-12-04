# -*- coding: utf-8 -*-
"""把外来文稿转成 Markdown。

支持 .md / .txt / .docx；.doc 只做识别并提示另存。

设计原则：
  1. 只读文本，绝不执行文件里的任何内容（宏、域代码、外部链接都不碰）；
  2. 任何格式问题都降级为正文，不中断整个导入；
  3. 认不准的东西宁可不猜（不自动识别"伪标题"），让人改比让程序猜错更省事；
  4. 解析全程在内存里完成，只有图片会落到文章目录。

对外只有 parse() 和几个异常类型。
"""
from __future__ import annotations

import io
import re
import zipfile
from pathlib import Path

# ── 限制 ────────────────────────────────────────────────────
MAX_BYTES = 10 * 1024 * 1024        # 单文件 10MB
MAX_CHARS = 200_000                 # 解析后正文上限
MAX_ZIP_MEMBERS = 2000              # docx 内部成员数
MAX_ZIP_UNPACKED = 100 * 1024 * 1024  # 解压后总量（防 zip 炸弹）

TEXT_EXT = {".md", ".markdown", ".txt"}
DOCX_EXT = {".docx", ".docm"}

# 魔数
ZIP_MAGIC = b"PK\x03\x04"
OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"   # Word 97-2003
RTF_MAGIC = b"{\\rtf"


class ImportError_(Exception):
    """导入失败。code 给前端做分支，message 直接展示给人。"""
    code = "E_IMPORT"

    def __init__(self, message: str, code: str | None = None):
        super().__init__(message)
        if code:
            self.code = code


class ExtError(ImportError_):
    code = "E_EXT"


class DocOldError(ImportError_):
    code = "E_DOC_OLD"


class EncodingError(ImportError_):
    code = "E_ENCODING"


class ParseError(ImportError_):
    code = "E_PARSE"


class EmptyError(ImportError_):
    code = "E_EMPTY"


class StructureError(ImportError_):
    code = "E_STRUCTURE"


# ── 前置校验 ────────────────────────────────────────────────

def sniff(filename: str, raw: bytes) -> str:
    """按内容判断真实格式，返回 md / txt / docx / doc / other。

    扩展名只用来提示，真正的判断靠魔数：改名骗不过去。
    """
    ext = Path(filename).suffix.lower()
    head = raw[:8]

    if head.startswith(OLE_MAGIC):
        return "doc"
    if head.startswith(RTF_MAGIC):
        return "other"
    if head.startswith(ZIP_MAGIC):
        # .docx 也是 zip，靠扩展名区分；改成 .zip 的文档仍按 docx 试
        return "docx" if ext in DOCX_EXT or ext in (".zip", "") else "docx"
    if b"\x00" in raw[:4096]:
        return "other"
    if ext in DOCX_EXT:
        # 扩展名说 docx 但内容不是 zip，按损坏处理
        return "other"
    return "md" if ext in (".md", ".markdown") else "txt"


def check_size(raw: bytes) -> None:
    if not raw:
        raise EmptyError("文件是空的（0 字节）")
    if len(raw) > MAX_BYTES:
        raise ImportError_(
            f"文件 {len(raw) / 1024 / 1024:.1f}MB，超过 10MB 上限。"
            "删掉几张图再试，或先转成 .md", "E_SIZE")


def _check_zip(raw: bytes) -> None:
    """zip 炸弹与 XXE 的前置检查，在交给 python-docx 之前做。"""
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            infos = z.infolist()
            if len(infos) > MAX_ZIP_MEMBERS:
                raise StructureError(f"文件内部有 {len(infos)} 个部件，结构异常，已拒绝解析")
            total = sum(i.file_size for i in infos)
            if total > MAX_ZIP_UNPACKED:
                raise StructureError(
                    f"文件解压后约 {total / 1024 / 1024:.0f}MB，异常膨胀，已拒绝解析")
            if "word/document.xml" not in z.namelist():
                raise ParseError("这不是一个 Word 文档（缺少 document.xml）")
            xml_head = z.read("word/document.xml")[:4096]
            if b"<!DOCTYPE" in xml_head or b"<!ENTITY" in xml_head:
                raise StructureError("文档里含外部实体声明，出于安全考虑拒绝解析")
    except zipfile.BadZipFile:
        raise ParseError("文件打不开，可能已损坏。用 Word 打开另存一次试试")


# ── 文本：编码与分段 ────────────────────────────────────────

def decode_text(raw: bytes) -> str:
    """依次尝试 UTF-8 / UTF-16 / GB18030。中文 Windows 的记事本默认 GBK。"""
    for enc in ("utf-8-sig", "utf-16", "gb18030"):
        try:
            text = raw.decode(enc)
            if "\ufffd" not in text:
                return text
        except (UnicodeDecodeError, UnicodeError):
            continue
    raise EncodingError("文本编码识别不出来。用记事本打开，另存为 UTF-8 后再导入")


def _join_lines(lines: list[str]) -> str:
    """把硬换行合并成一段。两侧都是中文就直接拼，涉及西文才补空格。"""
    out = ""
    for i, ln in enumerate(lines):
        ln = ln.strip()
        if not ln:
            continue
        if i == 0 or not out:
            out = ln
            continue
        if re.search(r"[A-Za-z0-9,;:]\s*$", out) and re.match(r"^[A-Za-z0-9]", ln):
            out += " " + ln
        else:
            out += ln
    return out


def text_to_markdown(text: str) -> tuple[str, str]:
    """纯文本 → Markdown。返回 (title, body)。

    分段规则：空行分段，段内硬换行合并。
    首行短、且紧跟空行时当作标题（最常见的"标题 / 空行 / 正文"写法）。
    """
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    blocks = [b for b in re.split(r"\n\s*\n", text) if b.strip()]

    title = ""
    if len(blocks) >= 2:
        first = blocks[0].strip()
        if len(first) <= 30 and "\n" not in first and not re.search(r"[。！？；：，、]$", first):
            title = first
            blocks = blocks[1:]

    paras = [_join_lines(b.split("\n")) for b in blocks]
    return title, "\n\n".join(p for p in paras if p)


# ── docx ────────────────────────────────────────────────────

_HEADING_RE = re.compile(r"^(?:heading|标题|titre|überschrift)\s*([1-6])$", re.I)


def _style_of(par) -> tuple[str, int]:
    """返回 (类型, 层级)。类型：title / h / li / num / p"""
    name = (par.style.name if par.style is not None else "") or ""
    low = name.strip().lower()
    if low in ("title", "标题", "文档标题"):
        return "title", 0
    m = _HEADING_RE.match(low)
    if m:
        return "h", int(m.group(1))
    if low.startswith(("list bullet", "list number", "列表段落", "列表")):
        return ("num", 0) if ("number" in low or "编号" in low) else ("li", 0)
    # 没有样式名时看大纲级别（Word 里用"正文"但设置了大纲级别的标题）
    try:
        lvl = par.paragraph_format.outline_level
        if lvl is not None and 0 <= int(lvl) < 6:
            return "h", int(lvl) + 1
    except (AttributeError, TypeError, ValueError):
        pass
    return "p", 0


def _runs_to_md(par) -> str:
    """段落里逐 run 转行内格式，同样的格式合并，避免 **a****b** 这种碎片。"""
    segs: list[tuple[str, bool, bool]] = []
    for run in par.runs:
        t = run.text
        if not t:
            continue
        bold, italic = bool(run.bold), bool(run.italic)
        if segs and segs[-1][1] == bold and segs[-1][2] == italic:
            segs[-1] = (segs[-1][0] + t, bold, italic)
        else:
            segs.append((t, bold, italic))

    out = []
    for t, bold, italic in segs:
        t = t.replace("\n", " ").replace("\t", " ")
        if not t.strip() and not t:
            continue
        # 行首行尾的空白放到标记外面，否则 **  文字** 会渲染失败
        lead = t[:len(t) - len(t.lstrip())]
        trail = t[len(t.rstrip()):]
        core = t.strip()
        if core:
            if bold and italic:
                core = f"***{core}***"
            elif bold:
                core = f"**{core}**"
            elif italic:
                core = f"*{core}*"
        out.append(lead + core + trail)
    return "".join(out).replace("  ", " ").strip()


def _iter_blocks(doc):
    """按文档顺序遍历段落与表格。python-docx 没有现成的顺序迭代器。"""
    from docx.oxml.ns import qn
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    body = doc.element.body
    for child in body.iterchildren():
        if child.tag == qn("w:p"):
            yield Paragraph(child, doc)
        elif child.tag == qn("w:tbl"):
            yield Table(child, doc)


def _table_to_md(table) -> list[str]:
    rows = []
    for row in table.rows:
        cells = []
        for c in row.cells:
            txt = " ".join(c.text.split())
            cells.append(txt.replace("|", "\\|"))
        if any(cells):
            rows.append(cells)
    if not rows:
        return []
    width = max(len(r) for r in rows)
    rows = [r + [""] * (width - len(r)) for r in rows]
    out = ["| " + " | ".join(rows[0]) + " |",
           "| " + " | ".join(["---"] * width) + " |"]
    out += ["| " + " | ".join(r) + " |" for r in rows[1:]]
    return out


def _save_image(doc, rid: str, images_dir: Path | None, counter: list[int],
                warnings: list[str]) -> str | None:
    """把 docx 里的一张图写到文章目录，返回相对路径。"""
    if images_dir is None:
        return None
    try:
        part = doc.part.related_parts[rid]
    except KeyError:
        warnings.append("文档里有一张图读不出来，已跳过")
        return None
    blob = part.blob
    ext = Path(str(part.partname)).suffix.lower()
    if ext not in (".png", ".jpg", ".jpeg", ".gif", ".bmp"):
        ext = ".png"
    if ext == ".bmp":
        ext = ".png"      # 微信不收 bmp，统一改名，内容仍按 bmp 存会坏，所以跳过
        warnings.append("文档里有一张 BMP 图，微信不支持，已跳过")
        return None
    counter[0] += 1
    name = f"doc-img-{counter[0]}{ext}"
    try:
        (images_dir / name).write_bytes(blob)
    except OSError as e:
        warnings.append(f"图片写入失败（{e}），已跳过")
        return None
    return f"images/{name}"


def _para_images(doc, par, images_dir, counter, warnings) -> list[str]:
    """段落里内嵌的图片，按顺序返回 markdown 片段。"""
    from docx.oxml.ns import qn

    out = []
    for drawing in par._element.findall(".//" + qn("w:drawing")):
        for blip in drawing.findall(".//" + qn("a:blip")):
            rid = blip.get(qn("r:embed"))
            if not rid:
                continue
            rel = _save_image(doc, rid, images_dir, counter, warnings)
            if rel:
                out.append(f"![]({rel})")
    return out


def docx_to_markdown(raw: bytes, images_dir: Path | None = None
                     ) -> tuple[str, str, list[str]]:
    """docx → (title, markdown body, warnings)。"""
    from docx import Document

    _check_zip(raw)
    try:
        doc = Document(io.BytesIO(raw))
    except Exception as e:  # noqa: BLE001  python-docx 的异常类型很杂
        raise ParseError(f"Word 文档解析失败（{type(e).__name__}）。用 Word 打开另存一次试试")

    warnings: list[str] = []
    counter = [0]
    lines: list[str] = []
    title = ""

    for block in _iter_blocks(doc):
        if block.__class__.__name__ == "Table":
            md = _table_to_md(block)
            if md:
                lines.extend(["", *md, ""])
            continue

        kind, level = _style_of(block)
        text = _runs_to_md(block)
        imgs = _para_images(doc, block, images_dir, counter, warnings)

        if kind == "title" and text and not title:
            title = text.replace("**", "").strip()
            continue
        if kind == "h" and text:
            lines.extend(["", "#" * min(6, level + 1) + " " + text, ""])
        elif kind in ("li", "num") and text:
            lines.append(("- " if kind == "li" else "1. ") + text)
        elif text:
            lines.extend(["", text, ""])
        for img in imgs:
            lines.extend(["", img, ""])

    body = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    if counter[0]:
        warnings.append(f"从文档里提取了 {counter[0]} 张图")
    return title, body, warnings


# ── 对外入口 ────────────────────────────────────────────────

def parse(filename: str, raw: bytes, images_dir: Path | None = None
          ) -> tuple[dict, str, list[str], str]:
    """统一入口。返回 (meta, markdown 正文, warnings, kind)。

    meta 里可能有 title / digest / author / date，来源是 .md 的 front matter；
    其他格式只有 title（或为空，由调用方用文件名兜底）。
    """
    check_size(raw)
    kind = sniff(filename, raw)

    if kind == "doc":
        raise DocOldError(
            "这是 Word 97-2003 格式（.doc），读不了。"
            "用 Word 或 WPS「另存为」.docx 后再导入")
    if kind == "other":
        raise ExtError(
            "文件内容和扩展名对不上，可能已损坏或者不是文档。"
            "支持 .md、.txt、.docx")

    warnings: list[str] = []
    meta: dict = {}

    if kind == "docx":
        title, body, warnings = docx_to_markdown(raw, images_dir)
        meta = {"title": title}
    else:
        # 源文件可能是 CRLF（Windows 记事本、Word 另存的 txt 都是）
        text = decode_text(raw).replace("\r\n", "\n").replace("\r", "\n")
        if kind == "md":
            meta, body = _split_fm(text)
            if not meta.get("title"):
                meta["title"] = _first_h1(body)
            if meta:
                warnings.append("文件里已有 front matter，已并入文章头信息")
        else:
            title, body = text_to_markdown(text)
            meta = {"title": title}

    body = re.sub(r"\n{3,}", "\n\n", body).strip()
    if len(body) > MAX_CHARS:
        raise ImportError_(
            f"正文 {len(body)} 字，超过单篇 {MAX_CHARS} 字上限。"
            "拆成几篇再导入", "E_TOO_LONG")
    if len(re.sub(r"\s", "", body)) < 20:
        raise EmptyError(
            "解析完成但没读到正文。如果内容在文本框、页眉或图片里，本工具读不到")

    return meta, body, warnings, kind


FM_RE = re.compile(r"^---\s*\r?\n(.*?)\r?\n---\s*\r?\n?", re.S)


def _split_fm(text: str) -> tuple[dict, str]:
    """剥掉 markdown 的 front matter，解析成字典；正文原样返回。"""
    m = FM_RE.match(text)
    if not m:
        return {}, text
    meta = {}
    for line in m.group(1).splitlines():
        if ":" in line and not line.strip().startswith("#"):
            k, v = line.split(":", 1)
            v = v.strip().strip("\"'")
            if k.strip() and v:
                meta[k.strip()] = v
    return meta, text[m.end():]


def _first_h1(body: str) -> str:
    h = re.search(r"^#\s+(.+)$", body, re.M)
    return h.group(1).strip() if h else ""

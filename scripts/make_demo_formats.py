"""Regenerate the optional demo documents in DOCX/XLSX/PPTX/PDF formats.

This is a maintainer helper, not a runtime dependency.  The Office files need
python-docx, openpyxl and python-pptx.  The PDF is built with a tiny standard-
library PDF writer using the non-embedded ``STSong-Light`` CID font, so it does
not need a browser or an external service.

Usage:
    python scripts/make_demo_formats.py
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "knowledge"
OUT.mkdir(parents=True, exist_ok=True)


def make_docx() -> None:
    from docx import Document
    from docx.shared import Pt

    doc = Document()
    doc.styles["Normal"].font.name = "Microsoft YaHei"
    doc.styles["Normal"].font.size = Pt(11)
    doc.add_heading("办公用品申领指南", level=1)
    doc.add_heading("申领时间", level=2)
    doc.add_paragraph(
        "办公用品每周三 14:00 至 17:00 在行政前台统一发放。"
        "员工应提前在 OA 填写《办公用品申领单》，经直属主管批准后领取。"
    )
    doc.add_heading("领用上限", level=2)
    doc.add_paragraph(
        "每位员工每月办公用品申领金额不超过 200 元。"
        "笔记本、签字笔、文件夹等常规用品按实际需要申领；"
        "打印纸和硒鼓由部门行政接口人统一领取，不计入个人额度。"
    )
    doc.add_heading("特殊用品", level=2)
    doc.add_paragraph(
        "人体工学键盘、显示器支架等单价超过 300 元的用品，"
        "须由部门负责人和行政部共同审批。员工离职时应将可重复使用的办公用品归还行政部。"
    )
    doc.save(OUT / "09-office-supplies.docx")
    print("created knowledge/09-office-supplies.docx")


def make_xlsx() -> None:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "新员工必修课"
    sheet.append(["培训项目", "课程", "学时", "完成时限", "负责部门"])
    for row in [
        ("新员工必修培训", "信息安全基础", 2, "入职 30 天内", "信息安全团队"),
        ("新员工必修培训", "产品概览", 1.5, "入职 30 天内", "产品部"),
        ("新员工必修培训", "研发规范", 2, "入职 30 天内", "研发效能部"),
        ("新员工必修培训", "合规与商业行为", 1, "入职 30 天内", "法务合规部"),
    ]:
        sheet.append(row)
    sheet.append([])
    sheet.append(["说明", "新员工必修培训须在入职 30 天内全部完成，未按期完成将暂停代码仓库权限。", "", "", ""])
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="236C57")
    for column, width in {"A": 20, "B": 22, "C": 10, "D": 18, "E": 20}.items():
        sheet.column_dimensions[column].width = width

    external = workbook.create_sheet("外部培训")
    external.append(["项目", "规定"])
    for row in [
        ("报销上限", "每人每年 3000 元"),
        ("申请条件", "入职满 6 个月，且上一年度绩效达到 B 及以上"),
        ("审批流程", "直属主管、部门负责人、人力资源部"),
        ("服务期", "单次报销超过 1500 元需签署 12 个月服务期协议"),
    ]:
        external.append(row)
    for cell in external[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="236C57")
    external.column_dimensions["A"].width = 16
    external.column_dimensions["B"].width = 58
    workbook.save(OUT / "10-training-catalog.xlsx")
    print("created knowledge/10-training-catalog.xlsx")


def make_pptx() -> None:
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.util import Inches, Pt

    presentation = Presentation()
    presentation.slide_width = Inches(13.333)
    presentation.slide_height = Inches(7.5)
    blank = presentation.slide_layouts[6]
    forest = RGBColor(0x17, 0x36, 0x2D)
    ember = RGBColor(0xC6, 0x6C, 0x45)
    ink = RGBColor(0x30, 0x41, 0x39)

    def add_slide(title: str, bullets: list[str]) -> None:
        slide = presentation.slides.add_slide(blank)
        background = slide.background.fill
        background.solid()
        background.fore_color.rgb = RGBColor(0xF7, 0xF4, 0xEC)
        title_box = slide.shapes.add_textbox(Inches(0.75), Inches(0.55), Inches(11.8), Inches(0.9))
        title_frame = title_box.text_frame
        title_frame.text = title
        title_frame.paragraphs[0].font.size = Pt(32)
        title_frame.paragraphs[0].font.bold = True
        title_frame.paragraphs[0].font.color.rgb = forest
        body_box = slide.shapes.add_textbox(Inches(0.8), Inches(1.8), Inches(11.6), Inches(4.8))
        body = body_box.text_frame
        body.word_wrap = True
        for index, bullet in enumerate(bullets):
            paragraph = body.paragraphs[0] if index == 0 else body.add_paragraph()
            paragraph.text = bullet
            paragraph.font.size = Pt(21)
            paragraph.font.color.rgb = ink
            paragraph.space_after = Pt(14)
        line = slide.shapes.add_shape(1, Inches(0.8), Inches(1.53), Inches(1.1), Inches(0.06))
        line.fill.solid()
        line.fill.fore_color.rgb = ember
        line.line.fill.background()

    add_slide("季度全员会安排", ["星禾科技 · 行政管理部", "每季度一次，让信息在组织内对齐。"])
    add_slide(
        "时间与形式",
        [
            "每季度最后一个月（3 月、6 月、9 月、12 月）的最后一个周五 15:00 至 16:30 举行季度全员会。",
            "如遇法定节假日，则提前至前一个工作日同一时间。",
            "线下主会场在杭州总部三楼培训室，其他办公室同步直播。",
        ],
    )
    add_slide(
        "议程",
        ["CEO 业务回顾", "季度荣誉员工颁奖", "OKR 对齐", "员工问答：提前 3 个工作日通过 OA 收集问题。"],
    )
    add_slide(
        "参会要求",
        [
            "全体员工参加。无法到场应提前向直属主管报备，并在会后 3 个工作日内观看回放。",
            "季度全员会的回放和问答纪要归档在内部知识库。",
        ],
    )
    presentation.save(OUT / "11-quarterly-townhall.pptx")
    print("created knowledge/11-quarterly-townhall.pptx")


# --------------------------------------------------------------------- PDF

_PDF_TITLE = "差旅异常情况处理补充说明"
_PDF_KICKER = "星禾科技 · 差旅管理补充文件"
_PDF_SUBTITLE = "适用场景：航班延误、航班取消、行李延误与临时行程变更"
_PDF_SECTIONS = [
    (
        "航班延误与取消",
        [
            "出差期间因航班延误超过 4 小时或航班取消产生的合理改签费、必要的一晚住宿费和往返机场交通费，可凭航空公司证明和合规票据报销，不受住宿分级上限限制，但须在报销单中注明“航班异常”。"
        ],
    ),
    (
        "行李延误",
        [
            "托运行李延误超过 6 小时的，可凭航空公司出具的延误证明报销必要的洗漱用品和换洗衣物，每人每次不超过 300 元。"
        ],
    ),
    (
        "行程变更",
        [
            "因客户或项目原因需要变更行程的，应取得直属主管书面同意。因个人原因延长行程产生的住宿、交通和餐饮费用由个人承担。"
        ],
    ),
]
_PDF_NOTE = (
    "本文件为“知源 Knowledge Ark”的演示资料，公司名称与条款均为虚构，"
    "仅用于展示 PDF 文本解析、切片与引用流程。"
)
_PDF_FOOTER = "文档版本：v1.0 · 归口部门：财务部 · 内部演示资料"


def _wrap_chars(text: str, max_chars: int) -> list[str]:
    lines: list[str] = []
    current = ""
    for char in text:
        if len(current) >= max_chars:
            # Avoid starting a new line with closing punctuation.
            if char in "，。；：、！？）】”’":
                current += char
                lines.append(current)
                current = ""
                continue
            lines.append(current)
            current = ""
        current += char
    if current:
        lines.append(current)
    return lines


def _pdf_text_hex(text: str) -> str:
    return text.encode("utf-16-be").hex().upper()


def _build_demo_pdf() -> bytes:
    """Build a one-page PDF that both viewers and pypdf can extract."""
    commands: list[str] = []
    used_codepoints: set[int] = set()

    def add_line(text: str, size: float, color: tuple[float, float, float], y: float) -> None:
        for char in text:
            if ord(char) > 0xFFFF:
                raise ValueError("demo PDF only supports BMP characters")
            used_codepoints.add(ord(char))
        r, g, b = color
        commands.append(
            f"{r} {g} {b} rg BT /F1 {size} Tf 1 0 0 1 54 {y} Tm "
            f"<{_pdf_text_hex(text)}> Tj ET\n"
        )

    forest = (0.09, 0.21, 0.18)
    green = (0.14, 0.42, 0.34)
    ember = (0.78, 0.42, 0.27)
    ink = (0.18, 0.25, 0.22)
    muted = (0.42, 0.48, 0.44)
    y = 786.0
    add_line(_PDF_KICKER, 9.0, ember, y)
    y -= 31.0
    add_line(_PDF_TITLE, 22.0, forest, y)
    y -= 21.0
    add_line(_PDF_SUBTITLE, 9.5, muted, y)
    y -= 30.0

    for heading, paragraphs in _PDF_SECTIONS:
        add_line(heading + "：", 14.0, green, y)
        y -= 21.0
        for paragraph in paragraphs:
            for line in _wrap_chars(paragraph, 41):
                add_line(line, 10.5, ink, y)
                y -= 18.5
        y -= 11.0

    y -= 8.0
    for line in _wrap_chars(_PDF_NOTE, 43):
        add_line(line, 9.5, muted, y)
        y -= 16.5
    y -= 9.0
    add_line(_PDF_FOOTER, 9.0, muted, y)
    content = "".join(commands).encode("ascii")

    entries = []
    codes = sorted(used_codepoints)
    for start in range(0, len(codes), 100):
        chunk = codes[start : start + 100]
        items = "".join(f"<{code:04X}> <{code:04X}>\n" for code in chunk)
        entries.append(f"{len(chunk)} beginbfchar\n{items}endbfchar\n")
    to_unicode = (
        "/CIDInit /ProcSet findresource begin\n"
        "12 dict begin\n"
        "begincmap\n"
        "/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def\n"
        "/CMapName /Adobe-Identity-UCS def\n"
        "/CMapType 2 def\n"
        "1 begincodespacerange\n<0000> <FFFF>\nendcodespacerange\n"
        + "".join(entries)
        + "endcmap\nCMapName currentdict /CMap defineresource pop\nend\nend\n"
    ).encode("ascii")

    title_hex = ("FEFF" + _PDF_TITLE.encode("utf-16-be").hex().upper()).encode("ascii")

    def stream(data: bytes) -> bytes:
        return b"<< /Length " + str(len(data)).encode("ascii") + b" >>\nstream\n" + data + b"\nendstream"

    objects: dict[int, bytes] = {
        1: b"<< /Type /Catalog /Pages 2 0 R >>",
        2: b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        3: (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
            b"/Resources << /Font << /F1 4 0 R >> >> /Contents 8 0 R >>"
        ),
        4: (
            b"<< /Type /Font /Subtype /Type0 /BaseFont /STSong-Light "
            b"/Encoding /UniGB-UCS2-H /DescendantFonts [5 0 R] /ToUnicode 7 0 R >>"
        ),
        5: (
            b"<< /Type /Font /Subtype /CIDFontType0 /BaseFont /STSong-Light "
            b"/CIDSystemInfo << /Registry (Adobe) /Ordering (GB1) /Supplement 2 >> "
            b"/FontDescriptor 6 0 R /DW 1000 >>"
        ),
        6: (
            b"<< /Type /FontDescriptor /FontName /STSong-Light /Flags 6 "
            b"/FontBBox [-25 -254 1000 880] /ItalicAngle 0 /Ascent 880 /Descent -120 "
            b"/CapHeight 700 /StemV 80 >>"
        ),
        7: stream(to_unicode),
        8: stream(content),
        9: b"<< /Title <" + title_hex + b"> /Producer (Knowledge Ark) >>",
    }
    output = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for number in sorted(objects):
        offsets.append(len(output))
        output += f"{number} 0 obj\n".encode("ascii") + objects[number] + b"\nendobj\n"
    xref = len(output)
    output += f"xref\n0 {len(objects) + 1}\n".encode("ascii")
    output += b"0000000000 65535 f \n"
    for offset in offsets[1:]:
        output += f"{offset:010d} 00000 n \n".encode("ascii")
    output += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R /Info 9 0 R >>\n"
        f"startxref\n{xref}\n%%EOF\n"
    ).encode("ascii")
    return bytes(output)


def make_pdf() -> None:
    pdf_path = OUT / "12-travel-irregularities.pdf"
    pdf_path.write_bytes(_build_demo_pdf())
    print(f"created knowledge/{pdf_path.name} ({pdf_path.stat().st_size} bytes)")


if __name__ == "__main__":
    make_docx()
    make_xlsx()
    make_pptx()
    make_pdf()

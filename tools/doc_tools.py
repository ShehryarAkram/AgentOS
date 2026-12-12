"""
Document Tools
Creates DOCX, PDF, Excel (XLSX), and PowerPoint (PPTX) files
All saved to workspace/
"""

import os

WORKSPACE = os.path.abspath("workspace")


def _path(filename):
    p = os.path.normpath(os.path.join(WORKSPACE, filename))
    if not p.startswith(WORKSPACE):
        raise ValueError("Path traversal blocked")
    os.makedirs(os.path.dirname(p), exist_ok=True)
    return p


def create_docx(filename: str, title: str, sections: list) -> str:
    """
    Create a Word document.
    sections: [{"heading": "...", "content": "...", "level": 1}]
    """
    try:
        from docx import Document
        from docx.shared import Pt, RGBColor
        from docx.enum.text import WD_ALIGN_PARAGRAPH

        doc = Document()

        # Title
        t = doc.add_heading(title, 0)
        t.alignment = WD_ALIGN_PARAGRAPH.CENTER

        for sec in sections:
            level = sec.get("level", 1)
            heading = sec.get("heading", "")
            content = sec.get("content", "")

            if heading:
                doc.add_heading(heading, level=level)
            if content:
                for para in content.split("\n"):
                    if para.strip():
                        doc.add_paragraph(para.strip())

        path = _path(filename if filename.endswith(".docx") else filename + ".docx")
        doc.save(path)
        return f"✅ DOCX created: {os.path.basename(path)}"
    except Exception as e:
        return f"❌ DOCX error: {e}"


def create_pdf(filename: str, title: str, content: str) -> str:
    """Create a PDF document with text content."""
    try:
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.lib.units import mm
        from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
        from reportlab.lib import colors

        path = _path(filename if filename.endswith(".pdf") else filename + ".pdf")
        doc = SimpleDocTemplate(path, pagesize=A4,
                                rightMargin=20*mm, leftMargin=20*mm,
                                topMargin=20*mm, bottomMargin=20*mm)
        styles = getSampleStyleSheet()
        story = [Paragraph(title, styles['Title']), Spacer(1, 12)]

        for line in content.split("\n"):
            line = line.strip()
            if not line:
                story.append(Spacer(1, 6))
            elif line.startswith("# "):
                story.append(Paragraph(line[2:], styles['Heading1']))
            elif line.startswith("## "):
                story.append(Paragraph(line[3:], styles['Heading2']))
            elif line.startswith("- ") or line.startswith("* "):
                story.append(Paragraph("• " + line[2:], styles['Normal']))
            else:
                story.append(Paragraph(line, styles['Normal']))

        doc.build(story)
        return f"✅ PDF created: {os.path.basename(path)}"
    except Exception as e:
        return f"❌ PDF error: {e}"


def create_excel(filename: str, sheets: list) -> str:
    """
    Create an Excel workbook.
    sheets: [{"name": "Sheet1", "headers": ["A","B"], "rows": [[1,2],[3,4]]}]
    """
    try:
        import openpyxl
        from openpyxl.styles import Font, PatternFill, Alignment
        from openpyxl.utils import get_column_letter

        wb = openpyxl.Workbook()
        wb.remove(wb.active)  # remove default sheet

        for sheet_def in sheets:
            ws = wb.create_sheet(title=sheet_def.get("name", "Sheet"))
            headers = sheet_def.get("headers", [])
            rows = sheet_def.get("rows", [])

            # Write headers with styling
            for col, header in enumerate(headers, 1):
                cell = ws.cell(row=1, column=col, value=header)
                cell.font = Font(bold=True, color="FFFFFF")
                cell.fill = PatternFill(start_color="4C72B0", end_color="4C72B0", fill_type="solid")
                cell.alignment = Alignment(horizontal="center")

            # Write data rows
            for row_idx, row in enumerate(rows, 2):
                for col_idx, val in enumerate(row, 1):
                    ws.cell(row=row_idx, column=col_idx, value=val)

            # Auto-width columns
            for col in ws.columns:
                max_len = max((len(str(c.value or "")) for c in col), default=0)
                ws.column_dimensions[get_column_letter(col[0].column)].width = min(max_len + 4, 40)

        path = _path(filename if filename.endswith(".xlsx") else filename + ".xlsx")
        wb.save(path)
        return f"✅ Excel created: {os.path.basename(path)} ({len(sheets)} sheets)"
    except Exception as e:
        return f"❌ Excel error: {e}"


def create_pptx(filename: str, title: str, slides: list) -> str:
    """
    Create a PowerPoint presentation.
    slides: [{"title": "...", "content": ["bullet1", "bullet2"], "notes": "..."}]
    """
    try:
        from pptx import Presentation
        from pptx.util import Inches, Pt, Emu
        from pptx.dml.color import RGBColor
        from pptx.enum.text import PP_ALIGN

        prs = Presentation()
        prs.slide_width  = Inches(13.33)
        prs.slide_height = Inches(7.5)

        # Title slide
        title_slide = prs.slides.add_slide(prs.slide_layouts[0])
        title_slide.shapes.title.text = title
        if title_slide.placeholders[1]:
            title_slide.placeholders[1].text = "Generated by AgentOS"

        # Content slides
        for slide_def in slides:
            slide = prs.slides.add_slide(prs.slide_layouts[1])
            slide.shapes.title.text = slide_def.get("title", "")

            tf = slide.placeholders[1].text_frame
            tf.clear()
            bullets = slide_def.get("content", [])
            for i, bullet in enumerate(bullets):
                if i == 0:
                    tf.paragraphs[0].text = bullet
                else:
                    p = tf.add_paragraph()
                    p.text = bullet
                    p.level = 0

            # Speaker notes
            notes = slide_def.get("notes", "")
            if notes:
                slide.notes_slide.notes_text_frame.text = notes

        path = _path(filename if filename.endswith(".pptx") else filename + ".pptx")
        prs.save(path)
        return f"✅ PPTX created: {os.path.basename(path)} ({len(slides)+1} slides)"
    except Exception as e:
        return f"❌ PPTX error: {e}"


def list_workspace_files() -> str:
    """List all files currently in workspace"""
    result = []
    for root, dirs, files in os.walk(WORKSPACE):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        level = root.replace(WORKSPACE, "").count(os.sep)
        rel = os.path.relpath(root, WORKSPACE)
        if rel != ".":
            result.append("  " * (level-1) + f"📁 {os.path.basename(root)}/")
        for f in files:
            size = os.path.getsize(os.path.join(root, f))
            result.append("  " * level + f"📄 {f}  ({size:,} bytes)")
    return "\n".join(result) if result else "Workspace is empty"

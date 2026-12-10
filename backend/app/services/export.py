"""Excel (OpenPyXL) export for reports: one styled sheet per table, money as numbers."""
from __future__ import annotations

import io
from datetime import date, datetime
from decimal import Decimal

from fastapi.responses import Response
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

HEADER_FILL = PatternFill("solid", fgColor="E2F3F1")
MONEY_FMT = '#,##0.00;[Red]-#,##0.00'
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _cell(v):
    if isinstance(v, Decimal):
        return float(v)
    return v


def add_sheet(wb: Workbook, title: str, headers: list[str], rows: list[list], *,
              subtitle: str | None = None, money_cols: set[int] | None = None,
              total_row: list | None = None) -> None:
    ws = wb.create_sheet(title[:31])
    r = 1
    ws.cell(r, 1, title).font = Font(bold=True, size=13)
    if subtitle:
        r += 1
        ws.cell(r, 1, subtitle).font = Font(italic=True, color="555555")
    r += 2
    for c, h in enumerate(headers, start=1):
        cell = ws.cell(r, c, h)
        cell.font, cell.fill = Font(bold=True), HEADER_FILL
        cell.alignment = Alignment(horizontal="center")
    money_cols = money_cols or set()
    for row in rows + ([total_row] if total_row else []):
        r += 1
        for c, v in enumerate(row, start=1):
            cell = ws.cell(r, c, _cell(v))
            if c - 1 in money_cols and isinstance(v, (Decimal, int, float)):
                cell.number_format = MONEY_FMT
            if isinstance(v, (date, datetime)):
                cell.number_format = "DD-MM-YYYY"
        if total_row is not None and row is total_row:
            for c in range(1, len(row) + 1):
                ws.cell(r, c).font = Font(bold=True)
    for c, h in enumerate(headers, start=1):
        width = max([len(str(h))] + [len(str(_cell(x[c - 1]) if c - 1 < len(x) else "")) for x in rows[:300]])
        ws.column_dimensions[get_column_letter(c)].width = min(max(width + 2, 10), 60)
    ws.freeze_panes = ws.cell(4 if not subtitle else 5, 1)


def workbook() -> Workbook:
    wb = Workbook()
    wb.remove(wb.active)
    return wb


def xlsx_response(wb: Workbook, filename: str) -> Response:
    buf = io.BytesIO()
    wb.save(buf)
    return Response(buf.getvalue(), media_type=XLSX,
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})

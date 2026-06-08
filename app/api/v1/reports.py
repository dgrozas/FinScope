"""Report generation endpoints — PDF and CSV exports."""
from datetime import date

from fastapi import APIRouter, Query
from fastapi.responses import Response

from app.api.deps import CurrentUser, DB
from app.analytics.report_generator import ReportGenerator

router = APIRouter(prefix="/reports", tags=["reports"])


@router.get("/monthly-pdf")
async def download_monthly_pdf(
    current_user: CurrentUser,
    db: DB,
    year: int = Query(default=None),
    month: int = Query(default=None, ge=1, le=12),
) -> Response:
    """
    Download the monthly executive PDF report.
    Suitable for CFO/management presentation.
    """
    if not year:
        year = date.today().year
    if not month:
        month = date.today().month

    generator = ReportGenerator(db, current_user.org_id, current_user.organization.name)
    pdf_bytes = await generator.generate_monthly_pdf(year, month)

    filename = f"finscope-report-{year}-{month:02d}.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


@router.get("/costs-csv")
async def download_costs_csv(
    current_user: CurrentUser,
    db: DB,
    start_date: date = Query(default=None),
    end_date: date = Query(default=None),
    provider: str | None = Query(default=None),
) -> Response:
    """
    Download cost breakdown as CSV.
    Compatible with Excel and BI tools (Power BI, Tableau, Metabase).
    """
    if not start_date:
        today = date.today()
        start_date = today.replace(day=1)
        end_date = today

    generator = ReportGenerator(db, current_user.org_id)
    csv_bytes = await generator.generate_costs_csv(start_date, end_date, provider)

    filename = f"finscope-costs-{start_date}-{end_date}.csv"
    return Response(
        content=csv_bytes,
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )

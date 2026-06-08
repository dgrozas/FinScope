"""
Report Generator — produces professional PDF and CSV exports.
PDF: executive monthly summary suitable for CFO presentation.
CSV: raw data dump for any view (costs, recommendations, alerts).

Uses ReportLab for PDF generation with FinScope branding.
"""
import io
import logging
import uuid
from datetime import date, timedelta

import pandas as pd
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import cm
from reportlab.platypus import (
    HRFlowable,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.analytics.anomaly import AnomalyDetector
from app.analytics.cost_engine import CostEngine
from app.analytics.recommendations import RecommendationEngine

logger = logging.getLogger(__name__)

# ── FinScope brand colors ──────────────────────────────────────────────────────
COLOR_PRIMARY = colors.HexColor("#6366F1")    # Indigo
COLOR_DARK = colors.HexColor("#0F172A")       # Slate 900
COLOR_LIGHT = colors.HexColor("#F8FAFC")      # Slate 50
COLOR_ACCENT = colors.HexColor("#10B981")     # Emerald
COLOR_DANGER = colors.HexColor("#EF4444")     # Red
COLOR_MUTED = colors.HexColor("#64748B")      # Slate 500


class ReportGenerator:

    def __init__(self, db: AsyncSession, org_id: uuid.UUID, org_name: str = "Your Organization"):
        self.db = db
        self.org_id = org_id
        self.org_name = org_name

    async def generate_monthly_pdf(
        self, year: int, month: int
    ) -> bytes:
        """
        Generate the monthly executive PDF report.
        Returns raw bytes — caller streams it as HTTP response.
        """
        start_date = date(year, month, 1)
        # Last day of month
        if month == 12:
            end_date = date(year + 1, 1, 1) - timedelta(days=1)
        else:
            end_date = date(year, month + 1, 1) - timedelta(days=1)

        engine = CostEngine(self.db, self.org_id)
        summary = await engine.get_summary(start_date, end_date)
        trend = await engine.get_trend(start_date, end_date)
        allocation = await engine.get_cost_allocation(start_date, end_date)

        rec_engine = RecommendationEngine(self.db, self.org_id)
        recs = await rec_engine.generate_and_save()
        total_saving = sum(r.estimated_saving_usd for r in recs[:10])

        buffer = io.BytesIO()
        doc = SimpleDocTemplate(
            buffer,
            pagesize=A4,
            topMargin=2*cm,
            bottomMargin=2*cm,
            leftMargin=2.5*cm,
            rightMargin=2.5*cm,
        )

        styles = getSampleStyleSheet()
        story = []

        # ── Header ──────────────────────────────────────────────────────────
        title_style = ParagraphStyle(
            "Title",
            parent=styles["Title"],
            textColor=COLOR_PRIMARY,
            fontSize=22,
            spaceAfter=6,
        )
        subtitle_style = ParagraphStyle(
            "Subtitle",
            parent=styles["Normal"],
            textColor=COLOR_MUTED,
            fontSize=11,
        )

        story.append(Paragraph("FinScope", title_style))
        story.append(Paragraph(
            f"Monthly Cloud Cost Report — {start_date.strftime('%B %Y')}",
            subtitle_style
        ))
        story.append(Paragraph(self.org_name, subtitle_style))
        story.append(HRFlowable(width="100%", thickness=2, color=COLOR_PRIMARY))
        story.append(Spacer(1, 0.5*cm))

        # ── Executive Summary ────────────────────────────────────────────────
        h2_style = ParagraphStyle("H2", parent=styles["Heading2"], textColor=COLOR_DARK, fontSize=13)
        body_style = ParagraphStyle("Body", parent=styles["Normal"], fontSize=10, leading=16)

        story.append(Paragraph("Executive Summary", h2_style))
        story.append(Spacer(1, 0.3*cm))

        delta_sign = "+" if summary.vs_previous_period_usd >= 0 else ""
        delta_color = "red" if summary.vs_previous_period_usd > 0 else "green"
        summary_text = (
            f"Total cloud spend for {start_date.strftime('%B %Y')}: "
            f"<b>${summary.total_usd:,.2f}</b> "
            f"(<font color='{delta_color}'>{delta_sign}${summary.vs_previous_period_usd:,.2f} "
            f"({delta_sign}{summary.vs_previous_period_pct:.1f}%)</font> vs previous period). "
            f"Untagged resources represent <b>{summary.untagged_pct:.1f}%</b> of spend, "
            f"hindering cost allocation accuracy."
        )
        story.append(Paragraph(summary_text, body_style))
        story.append(Spacer(1, 0.5*cm))

        # ── Spend by Provider ────────────────────────────────────────────────
        story.append(Paragraph("Spend by Cloud Provider", h2_style))
        story.append(Spacer(1, 0.2*cm))

        provider_data = [["Provider", "Spend (USD)", "% of Total"]]
        for p in sorted(summary.by_provider, key=lambda x: x.amount_usd, reverse=True):
            provider_data.append([
                p.provider.upper(),
                f"${p.amount_usd:,.2f}",
                f"{p.pct_of_total:.1f}%",
            ])

        provider_table = Table(provider_data, colWidths=[5*cm, 5*cm, 5*cm])
        provider_table.setStyle(self._table_style())
        story.append(provider_table)
        story.append(Spacer(1, 0.5*cm))

        # ── Top Services ─────────────────────────────────────────────────────
        story.append(Paragraph("Top 10 Services by Cost", h2_style))
        story.append(Spacer(1, 0.2*cm))

        svc_data = [["Service", "Provider", "Spend (USD)", "% of Total"]]
        for svc in summary.top_services[:10]:
            svc_data.append([
                svc.service,
                svc.provider.upper(),
                f"${svc.amount_usd:,.2f}",
                f"{svc.pct_of_total:.1f}%",
            ])
        svc_table = Table(svc_data, colWidths=[5*cm, 3*cm, 4*cm, 3*cm])
        svc_table.setStyle(self._table_style())
        story.append(svc_table)
        story.append(Spacer(1, 0.5*cm))

        # ── Cost Allocation ──────────────────────────────────────────────────
        if allocation:
            story.append(Paragraph("Cost Allocation by Team", h2_style))
            story.append(Spacer(1, 0.2*cm))
            alloc_data = [["Team", "Spend (USD)", "% of Total"]]
            for a in allocation:
                alloc_data.append([a.team, f"${a.amount_usd:,.2f}", f"{a.pct_of_total:.1f}%"])
            alloc_table = Table(alloc_data, colWidths=[6*cm, 5*cm, 4*cm])
            alloc_table.setStyle(self._table_style())
            story.append(alloc_table)
            story.append(Spacer(1, 0.5*cm))

        # ── Savings Opportunities ─────────────────────────────────────────────
        if recs:
            story.append(Paragraph("Top Savings Opportunities", h2_style))
            story.append(Spacer(1, 0.2*cm))
            story.append(Paragraph(
                f"FinScope identified <b>{len(recs)}</b> optimization opportunities "
                f"with a combined potential saving of <b>${total_saving:,.2f}/month</b>.",
                body_style
            ))
            story.append(Spacer(1, 0.3*cm))

            rec_data = [["Type", "Description", "Est. Saving/mo"]]
            for rec in sorted(recs, key=lambda r: r.estimated_saving_usd, reverse=True)[:8]:
                rec_data.append([
                    rec.rec_type.value.replace("_", " ").title(),
                    rec.title[:60] + ("..." if len(rec.title) > 60 else ""),
                    f"${rec.estimated_saving_usd:,.2f}",
                ])
            rec_table = Table(rec_data, colWidths=[4*cm, 9*cm, 3*cm])
            rec_table.setStyle(self._table_style())
            story.append(rec_table)
            story.append(Spacer(1, 0.5*cm))

        # ── Footer ───────────────────────────────────────────────────────────
        story.append(HRFlowable(width="100%", thickness=1, color=COLOR_MUTED))
        story.append(Spacer(1, 0.2*cm))
        story.append(Paragraph(
            f"Generated by FinScope | {date.today().strftime('%d %B %Y')} | Confidential",
            ParagraphStyle("Footer", parent=styles["Normal"], textColor=COLOR_MUTED, fontSize=8)
        ))

        doc.build(story)
        return buffer.getvalue()

    async def generate_costs_csv(
        self,
        start_date: date,
        end_date: date,
        provider: str | None = None,
    ) -> bytes:
        """Generate a CSV export of cost breakdown data."""
        engine = CostEngine(self.db, self.org_id)
        breakdown = await engine.get_breakdown(start_date, end_date, provider, limit=10000)

        rows = [
            {
                "date": b.date,
                "provider": b.provider,
                "service": b.service,
                "region": b.region,
                "resource_id": b.resource_id or "",
                "amount_usd": b.amount_usd,
                "tags": str(b.tags),
            }
            for b in breakdown
        ]
        df = pd.DataFrame(rows)
        return df.to_csv(index=False).encode("utf-8")

    def _table_style(self) -> TableStyle:
        return TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), COLOR_PRIMARY),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, 0), 10),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [COLOR_LIGHT, colors.white]),
            ("FONTNAME", (0, 1), (-1, -1), "Helvetica"),
            ("FONTSIZE", (0, 1), (-1, -1), 9),
            ("ALIGN", (0, 0), (-1, -1), "LEFT"),
            ("ALIGN", (1, 1), (-1, -1), "RIGHT"),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#E2E8F0")),
            ("TOPPADDING", (0, 0), (-1, -1), 6),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ])

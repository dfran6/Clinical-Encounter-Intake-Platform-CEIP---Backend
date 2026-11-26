from datetime import date, datetime, timedelta, timezone
import uuid

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.main_model import AuditAction, User
from src.modules.Audit.services import AuditService


class AnalyticsService:
    def __init__(self):
        self.audit_service = AuditService()

    @staticmethod
    def _tenant_id(user: User):
        # Clinic users are always scoped to their own tenant. The only global
        # analytics path is an explicitly authenticated Super Admin.
        if user.role == "super_admin":
            return None
        if user.tenant_id is None:
            raise HTTPException(status_code=403, detail="Analytics require a clinic user")
        return user.tenant_id

    @staticmethod
    def _date_range(start_date: date | None, end_date: date | None):
        end = end_date or datetime.now(timezone.utc).date()
        start = start_date or end - timedelta(days=29)
        if start > end:
            raise HTTPException(status_code=422, detail="start_date must be on or before end_date")
        if (end - start).days > 364:
            raise HTTPException(status_code=422, detail="Date range cannot exceed 365 days")
        return start, end

    async def diagnosis_frequency(
        self, user: User, session: AsyncSession, start_date: date | None, end_date: date | None
    ):
        tenant_id = self._tenant_id(user)
        start, end = self._date_range(start_date, end_date)
        tenant_filter = ""
        params = {"start_date": start, "end_date": end}
        if tenant_id is not None:
            tenant_filter = """
             AND note.tenant_id = :tenant_id
             AND encounter.tenant_id = :tenant_id
            """
            params["tenant_id"] = tenant_id
        statement = text("""
            SELECT diagnosis.value ->> 'code' AS diagnosis_code, COUNT(*)::int AS count
            FROM clinical_notes AS note
            JOIN encounters AS encounter
              ON encounter.id = note.encounter_id
             AND encounter.tenant_id = note.tenant_id
            CROSS JOIN LATERAL jsonb_array_elements(
                CASE
                    WHEN jsonb_typeof(note.extracted -> 'diagnoses') = 'array'
                    THEN note.extracted -> 'diagnoses'
                    ELSE '[]'::jsonb
                END
            ) AS diagnosis(value)
            WHERE encounter.occurred_at >= (CAST(:start_date AS date)::timestamp AT TIME ZONE 'UTC')
              AND encounter.occurred_at < ((CAST(:end_date AS date) + 1)::timestamp AT TIME ZONE 'UTC')
        """ + tenant_filter + """
            GROUP BY diagnosis.value ->> 'code'
            ORDER BY count DESC, diagnosis_code
        """)
        result = await session.execute(statement, params)
        rows = [dict(row._mapping) for row in result]
        audit_scope = str(tenant_id) if tenant_id is not None else "all-tenants"
        audit_id = uuid.uuid5(uuid.NAMESPACE_URL, f"{audit_scope}:diagnosis_frequency:{start}:{end}")
        await self.audit_service.log_access(session, user, AuditAction.read, "analytics_diagnosis_frequency", audit_id)
        await session.commit()
        return rows

    async def encounter_volume(
        self, user: User, session: AsyncSession, start_date: date | None, end_date: date | None
    ):
        tenant_id = self._tenant_id(user)
        start, end = self._date_range(start_date, end_date)
        tenant_filter = ""
        params = {"start_date": start, "end_date": end}
        if tenant_id is not None:
            tenant_filter = " AND tenant_id = :tenant_id"
            params["tenant_id"] = tenant_id
        statement = text("""
            SELECT (occurred_at AT TIME ZONE 'UTC')::date AS date, COUNT(*)::int AS count
            FROM encounters
            WHERE occurred_at >= (CAST(:start_date AS date)::timestamp AT TIME ZONE 'UTC')
              AND occurred_at < ((CAST(:end_date AS date) + 1)::timestamp AT TIME ZONE 'UTC')
        """ + tenant_filter + """
            GROUP BY (occurred_at AT TIME ZONE 'UTC')::date
            ORDER BY date
        """)
        result = await session.execute(statement, params)
        rows = [dict(row._mapping) for row in result]
        audit_scope = str(tenant_id) if tenant_id is not None else "all-tenants"
        audit_id = uuid.uuid5(uuid.NAMESPACE_URL, f"{audit_scope}:encounter_volume:{start}:{end}")
        await self.audit_service.log_access(session, user, AuditAction.read, "analytics_encounter_volume", audit_id)
        await session.commit()
        return rows

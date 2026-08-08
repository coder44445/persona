"""ORM model registry — import here so Alembic autogenerate and Base.metadata discover all tables."""
from app.infrastructure.database.models.audit_log import PersonaAuditLog
from app.infrastructure.database.models.persona import Persona
from app.infrastructure.database.models.preferences import PersonaPreferences

__all__ = ["Persona", "PersonaPreferences", "PersonaAuditLog"]

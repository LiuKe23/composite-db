from datetime import datetime
from sqlalchemy import Column, Integer, Text, DateTime, ForeignKey
from app.models.base import Base
from app.models.field_schema import DAMAGE_FIELDS


class DamageCharacterization(Base):
    __tablename__ = 'damage_characterization'
    id = Column(Integer, primary_key=True, autoincrement=True)
    condition_id = Column(Integer, ForeignKey('test_conditions.id'), nullable=False)
    for _name, _column in DAMAGE_FIELDS:
        locals()[_name] = _column
    del _name, _column
    remarks = Column(Text, comment='备注（扩展）')
    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)

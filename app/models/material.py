from datetime import datetime
from sqlalchemy import Column, Integer, Text, DateTime, ForeignKey
from app.models.base import Base
from app.models.field_schema import MATERIAL_FIELDS


class Material(Base):
    __tablename__ = 'materials'
    id = Column(Integer, primary_key=True, autoincrement=True)
    for _name, _column in MATERIAL_FIELDS:
        locals()[_name] = _column
    del _name, _column
    remarks = Column(Text, comment='备注（扩展）')
    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)

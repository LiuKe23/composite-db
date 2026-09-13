from datetime import datetime
from sqlalchemy import Column, Integer, Text, DateTime, ForeignKey
from app.models.base import Base
from app.models.field_schema import CONDITION_FIELDS


class TestCondition(Base):
    __tablename__ = 'test_conditions'
    id = Column(Integer, primary_key=True, autoincrement=True)
    material_id = Column(Integer, ForeignKey('materials.id'), nullable=False)
    process_id = Column(Integer, ForeignKey('fabrication_processes.id'), nullable=True)
    for _name, _column in CONDITION_FIELDS:
        locals()[_name] = _column
    del _name, _column
    remarks = Column(Text, comment='备注（扩展）')
    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)

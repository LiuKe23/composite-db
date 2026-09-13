from datetime import datetime
from sqlalchemy import Column, Integer, Text, DateTime, ForeignKey
from app.models.base import Base
from app.models.field_schema import PROPERTY_FIELDS


class MechanicalProperty(Base):
    __tablename__ = 'mechanical_properties'
    id = Column(Integer, primary_key=True, autoincrement=True)
    condition_id = Column(Integer, ForeignKey('test_conditions.id'), nullable=False)
    for _name, _column in PROPERTY_FIELDS:
        locals()[_name] = _column
    del _name, _column
    remarks = Column(Text, comment='备注（扩展）')
    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)

from datetime import datetime
from sqlalchemy import Column, Integer, Text, DateTime, ForeignKey
from app.models.base import Base
from app.models.field_schema import PROCESS_FIELDS


class FabricationProcess(Base):
    __tablename__ = 'fabrication_processes'
    id = Column(Integer, primary_key=True, autoincrement=True)
    material_id = Column(Integer, ForeignKey('materials.id'), nullable=False)
    for _name, _column in PROCESS_FIELDS:
        locals()[_name] = _column
    del _name, _column
    remarks = Column(Text, comment='备注（扩展）')
    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)

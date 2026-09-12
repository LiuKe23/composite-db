from datetime import datetime
from sqlalchemy import Column, Integer, String, DECIMAL, Text, DateTime, ForeignKey
from app.models.base import Base


class FabricationProcess(Base):
    """制备工艺参数表"""
    __tablename__ = 'fabrication_processes'

    id = Column(Integer, primary_key=True, autoincrement=True, comment='工艺ID')
    material_id = Column(Integer, ForeignKey('materials.id'), comment='材料ID')
    process_type = Column(String(50), comment='成型工艺类型')
    curing_temperature = Column(DECIMAL(5, 2), comment='固化温度(°C)')
    curing_time = Column(DECIMAL(6, 2), comment='固化时间(min)')
    curing_pressure = Column(DECIMAL(6, 2), comment='固化压力(MPa)')
    heating_rate = Column(DECIMAL(5, 2), comment='升温速率(°C/min)')
    cooling_rate = Column(DECIMAL(5, 2), comment='降温速率(°C/min)')
    vacuum_level = Column(DECIMAL(6, 2), comment='真空度(Pa)')
    remarks = Column(Text, comment='工艺备注')
    created_at = Column(DateTime, default=datetime.now, comment='创建时间')
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now, comment='更新时间')

    def __repr__(self):
        return f"<FabricationProcess(id={self.id}, type={self.process_type})>"

from datetime import datetime, date
from sqlalchemy import Column, Integer, String, DECIMAL, Text, DateTime, Date, ForeignKey
from app.models.base import Base


class TestCondition(Base):
    """高低温试验工况表"""
    __tablename__ = 'test_conditions'

    id = Column(Integer, primary_key=True, autoincrement=True, comment='工况ID')
    material_id = Column(Integer, ForeignKey('materials.id'), nullable=True, comment='材料ID')
    process_id = Column(Integer, ForeignKey('fabrication_processes.id'), nullable=True, comment='工艺ID')
    test_standard = Column(String(100), comment='测试标准')
    test_temperature = Column(DECIMAL(6, 2), comment='测试温度(°C)')
    holding_time = Column(DECIMAL(6, 2), comment='保温时间(min)')
    temperature_rate = Column(DECIMAL(5, 2), comment='升降温速率(°C/min)')
    humidity = Column(DECIMAL(4, 2), comment='环境湿度(%)')
    specimen_size = Column(String(100), comment='试样尺寸(mm)')
    specimen_thickness = Column(DECIMAL(5, 2), comment='试样厚度(mm)')
    loading_rate = Column(DECIMAL(6, 2), comment='加载速率(mm/min)')
    test_type = Column(String(50), comment='试验类型')
    test_batch = Column(String(50), comment='试验批次')
    test_date = Column(Date, comment='试验日期')
    operator = Column(String(50), comment='试验人员')
    remarks = Column(Text, comment='备注')
    created_at = Column(DateTime, default=datetime.now, comment='创建时间')
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now, comment='更新时间')

    def __repr__(self):
        return f"<TestCondition(id={self.id}, type={self.test_type}, temp={self.test_temperature})>"

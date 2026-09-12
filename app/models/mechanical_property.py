from datetime import datetime
from sqlalchemy import Column, Integer, String, DECIMAL, Text, DateTime, ForeignKey
from app.models.base import Base


class MechanicalProperty(Base):
    """高低温力学性能表"""
    __tablename__ = 'mechanical_properties'

    id = Column(Integer, primary_key=True, autoincrement=True, comment='性能ID')
    condition_id = Column(Integer, ForeignKey('test_conditions.id'), nullable=True, comment='工况ID')
    temperature_type = Column(String(20), comment='温度类型(room/high/low)')
    test_temperature = Column(DECIMAL(6, 2), comment='测试温度值(°C)')
    tensile_strength = Column(DECIMAL(8, 2), comment='拉伸强度(MPa)')
    tensile_modulus = Column(DECIMAL(8, 2), comment='拉伸模量(GPa)')
    compressive_strength = Column(DECIMAL(8, 2), comment='压缩强度(MPa)')
    compressive_modulus = Column(DECIMAL(8, 2), comment='压缩模量(GPa)')
    shear_strength = Column(DECIMAL(8, 2), comment='剪切强度(MPa)')
    shear_modulus = Column(DECIMAL(8, 2), comment='剪切模量(GPa)')
    elongation_at_break = Column(DECIMAL(5, 2), comment='断裂伸长率(%)')
    impact_energy = Column(DECIMAL(8, 2), comment='冲击能量(J/mm)')
    poisson_ratio = Column(DECIMAL(4, 3), comment='泊松比')
    failure_strain = Column(DECIMAL(5, 3), comment='失效应变')
    remarks = Column(Text, comment='备注')
    created_at = Column(DateTime, default=datetime.now, comment='创建时间')
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now, comment='更新时间')

    def __repr__(self):
        return f"<MechanicalProperty(id={self.id}, temp_type={self.temperature_type}, temp={self.test_temperature})>"

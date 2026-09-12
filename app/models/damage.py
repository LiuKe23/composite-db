from datetime import datetime
from sqlalchemy import Column, Integer, String, DECIMAL, Text, DateTime, ForeignKey
from app.models.base import Base


class DamageCharacterization(Base):
    """损伤表征与失效表"""
    __tablename__ = 'damage_characterization'

    id = Column(Integer, primary_key=True, autoincrement=True, comment='损伤ID')
    condition_id = Column(Integer, ForeignKey('test_conditions.id'), nullable=True, comment='工况ID')
    impact_energy_level = Column(DECIMAL(6, 2), comment='冲击能量级别(J)')
    cai_residual_strength = Column(DECIMAL(8, 2), comment='CAI残余强度(MPa)')
    failure_mode = Column(String(100), comment='失效模式分类')
    cscan_damage_area = Column(DECIMAL(8, 2), comment='C扫描损伤面积(mm²)')
    damage_depth = Column(DECIMAL(5, 2), comment='损伤深度(mm)')
    failure_location = Column(String(100), comment='失效位置')
    microscopy_image_path = Column(String(255), comment='显微图像路径')
    test_report_path = Column(String(255), comment='检测报告路径')
    remarks = Column(Text, comment='备注')
    created_at = Column(DateTime, default=datetime.now, comment='创建时间')
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now, comment='更新时间')

    def __repr__(self):
        return f"<DamageCharacterization(id={self.id}, failure_mode={self.failure_mode})>"

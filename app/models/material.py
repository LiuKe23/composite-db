from datetime import datetime
from sqlalchemy import Column, Integer, String, DECIMAL, Text, DateTime
from app.models.base import Base


class Material(Base):
    """材料基础参数表"""
    __tablename__ = 'materials'

    id = Column(Integer, primary_key=True, autoincrement=True, comment='材料ID')
    material_type = Column(String(50), comment='材料类别')
    grade = Column(String(100), comment='牌号')
    fiber_model = Column(String(100), comment='纤维型号')
    resin_type = Column(String(100), comment='基体树脂')
    layup_method = Column(String(100), comment='铺层方式')
    density = Column(DECIMAL(5, 2), comment='密度(g/cm³)')
    tg_temperature = Column(DECIMAL(5, 2), comment='玻璃化转变温度(°C)')
    fiber_volume_fraction = Column(DECIMAL(5, 2), comment='纤维体积含量(%)')
    supplier = Column(String(100), comment='供应商')
    remarks = Column(Text, comment='备注')
    created_at = Column(DateTime, default=datetime.now, comment='创建时间')
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now, comment='更新时间')

    def __repr__(self):
        return f"<Material(id={self.id}, type={self.material_type}, grade={self.grade})>"

from sqlalchemy.orm import Session
from sqlalchemy import or_, and_
from app.models import (
    Material,
    MechanicalProperty,
    TestCondition
)


class QueryService:
    """数据查询服务层"""

    def __init__(self, db_session: Session):
        self.db = db_session

    def search_materials(self, material_type=None, grade=None, fiber_model=None):
        """
        按条件查询材料
        :param material_type: 材料类别
        :param grade: 牌号
        :param fiber_model: 纤维型号
        :return: 材料列表
        """
        query = self.db.query(Material)

        # 动态添加查询条件
        if material_type:
            query = query.filter(Material.material_type.like(f'%{material_type}%'))
        if grade:
            query = query.filter(Material.grade.like(f'%{grade}%'))
        if fiber_model:
            query = query.filter(Material.fiber_model.like(f'%{fiber_model}%'))

        return query.order_by(Material.id.desc()).all()

    def search_mechanical_properties(self, temperature_type=None, min_temp=None, max_temp=None):
        """
        查询力学性能数据
        :param temperature_type: 温度类型 (room/high/low)
        :param min_temp: 最低温度
        :param max_temp: 最高温度
        :return: 力学性能列表
        """
        query = self.db.query(MechanicalProperty)

        if temperature_type:
            query = query.filter(MechanicalProperty.temperature_type == temperature_type)

        if min_temp is not None:
            query = query.filter(MechanicalProperty.test_temperature >= min_temp)

        if max_temp is not None:
            query = query.filter(MechanicalProperty.test_temperature <= max_temp)

        return query.order_by(MechanicalProperty.id.desc()).all()

    def get_all_material_types(self):
        """获取所有材料类别（去重）"""
        result = self.db.query(Material.material_type).distinct().all()
        return [r[0] for r in result if r[0]]

    def get_all_grades(self):
        """获取所有牌号（去重）"""
        result = self.db.query(Material.grade).distinct().all()
        return [r[0] for r in result if r[0]]

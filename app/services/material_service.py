from sqlalchemy.exc import SQLAlchemyError
from app.models import Material, FabricationProcess, TestCondition
from app.services.material_validation import FIELDS

class MaterialInUse(ValueError):
    pass

class MaterialService:
    def __init__(self, db_session):
        self.db = db_session

    def get_all_materials(self, page=1, per_page=20, **filters):
        query = self.db.query(Material)
        for name in ('material_type', 'grade', 'fiber_model'):
            if filters.get(name):
                query = query.filter(getattr(Material, name).contains(filters[name], autoescape=True))
        total = query.count()
        return query.order_by(Material.id.desc()).offset((page - 1) * per_page).limit(per_page).all(), total

    def get_material_by_id(self, material_id):
        return self.db.get(Material, material_id)

    def _save(self, material, data):
        try:
            for name, _, _ in FIELDS:
                if name in data:
                    setattr(material, name, data[name])
            self.db.add(material)
            self.db.commit()
            return material
        except SQLAlchemyError:
            self.db.rollback()
            raise

    def create_material(self, data):
        return self._save(Material(), data)

    def update_material(self, material_id, data):
        material = self.get_material_by_id(material_id)
        return self._save(material, data) if material else None

    def delete_material(self, material_id):
        try:
            material = self.get_material_by_id(material_id)
            if material is None:
                return False
            has_process = self.db.query(FabricationProcess.id).filter_by(material_id=material_id).first()
            has_condition = self.db.query(TestCondition.id).filter_by(material_id=material_id).first()
            if has_process or has_condition:
                raise MaterialInUse('该材料已有制备工艺或试验工况，不能删除。')
            self.db.delete(material)
            self.db.commit()
            return True
        except (SQLAlchemyError, MaterialInUse):
            self.db.rollback()
            raise

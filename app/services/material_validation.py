from app.models import Material
from app.services.field_validation import describe, validate_columns

MATERIAL_FORM = [describe(c) for c in Material.__table__.columns
                 if c.name not in {'id', 'created_at', 'updated_at'}]
FIELDS = [(f['name'], f['label'], None if f['type'] == 'number' else f['length']) for f in MATERIAL_FORM]

def validate_material(form):
    return validate_columns(Material, MATERIAL_FORM, form)

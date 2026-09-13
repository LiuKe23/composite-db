from flask import Blueprint, current_app, request, render_template, Response
from app.models import Material, TestCondition, MechanicalProperty
from app.services.analysis_service import METRICS, COLORS, parse_filters, measurements, chart_svg

analysis_bp = Blueprint('analysis', __name__)


@analysis_bp.get('/')
def index():
    db = current_app.db_session
    available = db.query(Material).order_by(Material.id).all()
    default_ids = [row[0] for row in db.query(Material.id).join(TestCondition, TestCondition.material_id == Material.id)
                   .join(MechanicalProperty, MechanicalProperty.condition_id == TestCondition.id)
                   .distinct().order_by(Material.id).limit(6).all()]
    filters, errors = parse_filters(request.args, available, default_ids)
    points, missing = [], 0
    if not errors:
        points, missing, errors = measurements(db, filters)
    color_map = {mid: COLORS[index % len(COLORS)] for index, mid in enumerate(filters['material_ids'])}
    svg = chart_svg(points, filters['metric'], filters['connect'], color_map) if not errors else ''
    options = {name:[row[0] for row in db.query(getattr(TestCondition, name)).filter(
                        getattr(TestCondition, name).isnot(None)).distinct().order_by(getattr(TestCondition, name)).all() if row[0]]
               for name in ('test_type','test_standard')}
    if request.args.get('download') == 'svg' and svg:
        response = Response(svg, mimetype='image/svg+xml')
        response.headers['Content-Disposition'] = 'attachment; filename="temperature-performance.svg"'
        return response
    return render_template('analysis/index.html', available=available, filters=filters, errors=errors,
                           metrics=METRICS, options=options, points=points, missing=missing, svg=svg,
                           colors=color_map, metric=METRICS[filters['metric']]), 400 if errors else 200

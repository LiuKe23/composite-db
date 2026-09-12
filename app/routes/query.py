from flask import Blueprint, redirect, request, url_for
query_bp = Blueprint('query', __name__)

@query_bp.get('/')
def index():
    target = url_for('material.index')
    if request.query_string:
        target += '?' + request.query_string.decode('ascii', errors='replace')
    return redirect(target)

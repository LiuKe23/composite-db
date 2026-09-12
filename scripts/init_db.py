"""
数据库初始化脚本
创建所有数据表
"""
import sys
from pathlib import Path

# 添加项目根目录到 Python 路径
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from app.config import settings
from app.models import (
    Base,
    Material,
    FabricationProcess,
    TestCondition,
    MechanicalProperty,
    DamageCharacterization
)


def init_database():
    """初始化数据库表结构"""
    print("=" * 50)
    print("数据库初始化")
    print("=" * 50)

    print(f"\n数据库连接: {make_url(settings.database_url).render_as_string(hide_password=True)}")

    try:
        # 创建数据库引擎
        engine = create_engine(settings.database_url, echo=True)

        print("\n开始创建数据表...")

        # 创建所有表
        Base.metadata.create_all(engine)

        print("\n" + "=" * 50)
        print("数据表创建成功！")
        print("=" * 50)
        print("\n已创建的表:")
        print("  1. materials               - 材料基础参数表")
        print("  2. fabrication_processes   - 制备工艺参数表")
        print("  3. test_conditions         - 高低温试验工况表")
        print("  4. mechanical_properties   - 高低温力学性能表")
        print("  5. damage_characterization - 损伤表征与失效表")
        print("\n" + "=" * 50)

        return True

    except Exception as e:
        print(f"\n[ERROR] 数据表创建失败！")
        print(f"错误信息: {str(e)}")
        print("\n请检查:")
        print("  1. 数据库连接是否正常（可运行 scripts/check_db.py 验证）")
        print("  2. 数据库用户是否有创建表的权限")
        print("\n" + "=" * 50)
        return False


if __name__ == "__main__":
    success = init_database()
    sys.exit(0 if success else 1)

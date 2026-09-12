"""
数据库连接验证脚本
运行此脚本检查数据库连接是否正常
"""
import sys
from pathlib import Path

# 添加项目根目录到 Python 路径
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from app.config import settings


def check_database_connection():
    """验证数据库连接"""
    print("=" * 50)
    print("数据库连接验证")
    print("=" * 50)

    print(f"\n配置信息:")
    print(f"  主机: {settings.DB_HOST}")
    print(f"  端口: {settings.DB_PORT}")
    print(f"  用户: {settings.DB_USER}")
    print(f"  数据库: {settings.DB_NAME}")
    print(f"  连接字符串: {make_url(settings.database_url).render_as_string(hide_password=True)}")

    try:
        print("\n正在连接数据库...")
        engine = create_engine(settings.database_url, echo=False, connect_args={'connect_timeout': 3})

        with engine.connect() as conn:
            # 测试查询
            result = conn.execute(text("SELECT VERSION()"))
            version = result.fetchone()[0]
            print(f"[OK] 数据库连接成功！")
            print(f"  MySQL 版本: {version}")

            # 检查数据库是否存在
            result = conn.execute(text("SELECT DATABASE()"))
            current_db = result.fetchone()[0]
            print(f"  当前数据库: {current_db}")

            # 检查表是否存在
            result = conn.execute(text("SHOW TABLES"))
            tables = result.fetchall()
            if tables:
                print(f"\n当前数据库中的表:")
                for table in tables:
                    print(f"  - {table[0]}")
            else:
                print(f"\n当前数据库中没有表，请运行 init_db.py 创建表结构")

        print("\n" + "=" * 50)
        print("验证完成！数据库连接正常。")
        print("=" * 50)
        return True

    except Exception as e:
        print(f"\n[ERROR] 数据库连接失败！")
        print(f"错误信息: {str(e)}")
        print("\n请检查:")
        print("  1. Docker 容器 composite-mysql 是否正在运行")
        print("  2. .env 文件中的配置是否正确")
        print("  3. 防火墙是否阻止了端口 3307")
        print("\n" + "=" * 50)
        return False


if __name__ == "__main__":
    success = check_database_connection()
    sys.exit(0 if success else 1)

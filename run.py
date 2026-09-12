"""
应用启动入口
"""
from app import create_app

app = create_app()

if __name__ == '__main__':
    print("=" * 50)
    print("复合材料高低温性能数据库系统")
    print("=" * 50)
    print("访问地址: http://localhost:5000")
    print("=" * 50)
    app.run(host='127.0.0.1', port=5000, debug=False)

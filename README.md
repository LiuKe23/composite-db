# 复合材料高低温性能数据库 · 最小 Demo

基于 Flask、SQLAlchemy、MySQL 8 的本机材料管理演示。无需前端构建或外部 CDN，模板、CSS 和 JavaScript 均保存在项目内。

## 已实现

- 首页、材料目录、录入/编辑表单、详情页。
- 材料增删改查，材料类别/牌号/纤维型号组合模糊筛选，每页 20 条。
- 表单 CSRF、字段校验、保存失败回滚及输入保留、中文成功/失败提示。
- 删除前勾选确认；有关联制备工艺或试验工况的材料禁止删除。
- 明确标注“演示用途，非实验实测”的 8 条材料，可重复导入。
- 工艺、工况、性能、损伤模型保留，但本轮没有相应管理页面、导入导出、图表、附件上传或用户账户。

## 启动

建议 Python 3.10+。在 PowerShell 中进入项目：

```powershell
Set-Location F:\claudecode-pro\composite-db
$env:PYTHONIOENCODING = "utf-8"
python -m pip install -r requirements.txt
```

项目根目录的 .env 配置 DB_HOST、DB_PORT、DB_USER、DB_PASSWORD、DB_NAME；不要将真实密码提交到版本库。配置从项目根目录读取，不受当前工作目录影响。可配置 SECRET_KEY 为随机长字符串；不配置时每次进程启动生成临时密钥，重启后旧表单需刷新。

### 数据库

先打开 Docker Desktop，等待引擎就绪。已有容器时：

```powershell
docker ps -a --filter name=composite-mysql
docker start composite-mysql
python scripts/check_db.py
```

当前机器使用已有 composite-mysql 容器、3307 端口和 composite-mysql-data 持久化卷。不要重建这个容器或删除其卷。

只有在没有同名容器、目标端口空闲，并准备创建全新实例时，才使用：

```powershell
docker compose up -d --wait
```

新实例配置要求 DB_USER=root、DB_HOST=localhost，密码、端口和库名取自 .env；新数据卷为 composite-demo-mysql-data，与当前已有卷分开。不要使用 docker compose down -v 删除数据卷。

### 检查表结构及示例数据

```powershell
python scripts/prepare_demo.py
python scripts/seed_demo.py
python run.py
```

访问 http://127.0.0.1:5000 。服务只监听本机，debug 关闭。终端按 Ctrl+C 停止服务；数据仍保存在 MySQL 卷中。

prepare_demo.py 先输出已有表的记录数，只创建缺失表；若需要扩展 materials.fiber_volume_fraction 的精度，会先将现有数据库的表结构和记录备份为 data/backups/*.sql，再将 DECIMAL(4,2) 扩为 DECIMAL(5,2)。遇到其他精度不自动修改。执行期间应暂停录入；备份是面向当前五张数据表的 SQL 导出，不包含数据库账户、触发器和存储过程。备份应导入到独立空库进行恢复检查，不要直接覆盖正在使用的数据库。

旧 scripts/init_db.py 仅负责创建缺失表，不能升级已有字段；本 Demo 应优先运行 prepare_demo.py。

seed_demo.py 以固定 DEMO-* 牌号判断是否已存在：已有同牌号的任何记录都跳过，不修改其内容。导入不会在应用启动时自动执行；删除或改名后的样例在再次运行脚本时会补回对应固定牌号。

## 演示流程

1. 首页进入“材料目录”，查看 8 条演示材料。
2. 类别输入“碳纤维”、纤维型号输入“T700”，查询组合筛选结果。
3. 点击“录入材料”，填写材料类别、牌号；按需填写其余参数。
4. 保存后从列表打开详情，点击“修改材料”并保存，刷新确认数据仍在。
5. 详情底部展开“删除这条材料记录”，勾选确认并删除自己新增的演示记录。

材料类别、牌号必填；文本长度匹配表字段，备注最多 5000 字。数值允许最多两位小数；密度范围为 (0, 999.99]，玻璃化转变温度范围为 [-999.99, 999.99]，纤维体积含量范围为 [0, 100]。未知值留空，不需要用 0 代替。筛选中的 % 和 _ 按普通字符处理。

## 页面接口

| 方法 | 路径 | 功能 |
|---|---|---|
| GET | / | 首页 |
| GET | /material/ | 列表，参数 material_type、grade、fiber_model、page |
| GET / POST | /material/new | 新增 |
| GET | /material/<id> | 详情 |
| GET / POST | /material/<id>/edit | 修改 |
| POST | /material/<id>/delete | 删除，要求 csrf_token 和 confirm=yes |
| GET | /query/ | 保留查询参数跳转到材料目录 |

不存在记录返回 404；字段或 CSRF 校验失败返回 400；数据库失败返回 503；过大请求返回 413。GET 不执行删除。没有独立 JSON API。

## 测试

```powershell
python -B -m unittest discover -s tests -v
python -B scripts/test_mysql.py
```

第一条使用临时 SQLite 内存数据库，仅用于快速测试；实际应用仍使用 MySQL。
第二条使用 .env 连接 MySQL，创建随机命名的 composite_demo_test_* 独立测试库，测试结束后只删除本次创建的测试库。运行账号需具备创建/删除测试库权限，测试不清理业务库。

覆盖增删改查、重新创建应用后的持久化读取（MySQL）、中文及 HTML 转义、组合筛选和分页、空结果、数值边界和字段长度、CSRF、删除确认、关联删除保护、数据库失败回滚、重复导入与已有数据保留。

## 本次验证记录（2026-09-12）

- 现有 MySQL 8.0.46 恢复连接；原有五张表各 0 行，迁移前已备份。
- 字段精度已调整，示例导入新增 8 条；再次导入新增 0 条。
- SQLite 与独立 MySQL 测试库均通过 8 组自动化测试。
- 浏览器连接实际业务库，完成中文临时记录的新增、筛选、详情、修改、刷新、100.00% 存储和删除；保留 8 条示例记录。

内部演示项目。

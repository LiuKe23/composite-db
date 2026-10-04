# Windows 本机安装与交付

交付版本 2026.10.04-rc3。已整合此前两轮维护修复，无需叠加补丁。适用于单人 Windows 本机演示，应用只监听 127.0.0.1。目标电脑的安装、重启及业务演示必须现场记录后才能签署最终验收。

## 收到交付包先校验

使用独立取得的交付ZIP与同名.sha256文件，在解压后的software目录执行：

```powershell
py -3.10 scripts/verify_delivery.py "交付ZIP完整路径" --checksum-file "同名.sha256完整路径"
```

校验程序仅使用Python标准库，无需先安装项目依赖，不解压或运行包内内容。它检查整包摘要、清单、每个文件的大小和摘要，并拒绝额外文件、重复名称、非法路径、符号链接和加密项。未提供独立摘要时只能确认内部自洽，不能证明来源可信。SHA256不是数字签名；ZIP及摘要都应从可信交付方取得。

校验失败时不要继续安装，应重新获取文件。打包过程先写临时文件并完整校验，再发布最终ZIP名称，不覆盖已有交付包。

## 首次安装

准备 Python 3.10（64 位）、Docker Desktop 和首次联网安装条件。解压到可写目录，路径不要求与开发电脑一致。在软件目录打开 PowerShell，按顺序执行：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\manage.ps1 -Action Install
powershell -NoProfile -ExecutionPolicy Bypass -File .\manage.ps1 -Action Configure
powershell -NoProfile -ExecutionPolicy Bypass -File .\manage.ps1 -Action Database
powershell -NoProfile -ExecutionPolicy Bypass -File .\manage.ps1 -Action Initialize
powershell -NoProfile -ExecutionPolicy Bypass -File .\manage.ps1 -Action DemoData
powershell -NoProfile -ExecutionPolicy Bypass -File .\manage.ps1 -Action Check
powershell -NoProfile -ExecutionPolicy Bypass -File .\manage.ps1 -Action Start
```

Install 找不到 Python 时增加 `-Python "本机 Python 3.10 的 python.exe 完整路径"`。安装使用 requirements.lock.txt，不复制开发机虚拟环境。Bypass 只作用于本次进程，不永久修改系统策略。

Configure 不覆盖已有 .env；密码交互输入，不在终端显示。新容器可以留空密码，由工具生成随机值写入本机 .env。默认数据库端口3307，端口已占用时应在创建容器前选择其他空闲端口。不得修改其他项目容器或删除数据卷。

Database 创建独立 composite-delivery-mysql 容器和 composite-delivery-mysql-data 卷；同名资源无法确认归属时拒绝接管。已有 MySQL 8 服务时填写其连接配置、由管理员提供独立库，跳过 Database。Initialize 只在全空数据库建五表；已有结构只检查，不自动迁移。DemoData 是明确执行的可选步骤，全部标为非实验实测。

## 日常使用

打开 Docker Desktop 并等待引擎就绪，再执行 Start，访问 http://127.0.0.1:5000/material/ 。关闭命令终端不停止后台服务。Start 重复执行复用同一服务；Status 查看状态；Stop 只停止归属明确的本项目服务，保留 MySQL 与数据卷。

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\manage.ps1 -Action Status
powershell -NoProfile -ExecutionPolicy Bypass -File .\manage.ps1 -Action Stop
```

重启 Windows 后数据保留，但须等待 Docker 就绪并重新执行 Start；本版本没有配置 Windows 登录自动启动或定时备份。应用端口冲突可以对 Check 和 Start 同时指定 `-Port 5001`。普通启动不安装、不迁移、不导入、不覆盖配置。

## 联合备份与恢复

页面“备份与恢复”可以创建、校验和下载联合包。文件包含五表 JSON、附件、报告资料包与 SHA256 清单。资料包可能包含真实报告，请仅受控保存。定期另存到不同物理介质；本版本不自动调度。

备份校验同时执行与表单一致的必填项、数值范围和失效模式规则。即使摘要正确，百分比越界、非正密度、低于绝对零度、空白必填项等也会被拒绝。提示包含表名、记录编号及问题字段；恢复在创建表和写入数据之前完成这些校验，不会替用户修正原值。旧备份如含不合规记录，应保留原包并核对来源，不要手工改摘要绕过校验。

```powershell
.venv\Scripts\python.exe scripts\backup.py create
.venv\Scripts\python.exe scripts\backup.py verify "备份ZIP完整路径"
.venv\Scripts\python.exe scripts\backup.py restore "备份ZIP完整路径" --database composite_restored_20261002 --uploads "本机尚不存在的新附件目录完整路径"
```

恢复要求新库名与新目录，禁止覆盖原库。先 Stop，完成恢复与数量、内容和文件摘要校验，再手动调整 .env 中 DB_NAME、ATTACHMENT_ROOT，执行 Check 和 Start。保留原 .env 的受控副本用于回退，密码不得放入截图或公共版本库。恢复失败若留下空表，不直接复用目标，应调查后换新名称。

## 故障处理

Check 和首次 Start 会分别检查运行、附件、备份目录的可写性及各自所在磁盘的剩余空间，每处至少需要 512 MB。该值是启动检查下限，不代表足够保存任意规模的数据；使用外接盘时须先连接并确认盘符。检查也核对五张表的主键、字段类型、必填约束和外键，不会自动修复结构。

- 依赖安装失败：检查网络与 pip 镜像设置，重新 Install；不删除原数据库。
- 数据库连接失败：确认 Docker 引擎、数据库容器及 .env 主机端口，勿把密码粘贴到反馈记录。
- 端口被占用：切换本项目端口或由原服务所有者处理；工具不会终止其他进程。
- 结构不一致：停止使用并交维护人员核查；不得盲目执行迁移或用空模板覆盖业务表。
- 文件缺失或摘要不符：保留问题包，使用验证通过的备份在新目标恢复，不伪造缺失附件。
- 页面操作失败：保留时间、页面和无敏感信息的错误提示；运行日志在 data/runtime/app.log。

## 五分钟演示及现场签字

0—1分钟：材料目录查询并查看非实测演示标识。1—2分钟：打开 DEMO-CHAIN-001，查看工艺、工况、性能及损伤关联。2—3分钟：新增临时材料、编辑100%体积分数、刷新验证保存；展示有关联记录不能删除。3—4分钟：Excel 模板、导入预览与性能分析。4—5分钟：附件预览、联合备份校验，说明恢复只在新目标进行。

现场另行验证关闭终端、停止重启与电脑重启后的数据保存。记录电脑标识、执行人、日期、软件包SHA256、每项实际结果、问题及复测结果，交接双方签字。账号权限、操作审计、定时备份、多人并发和长期稳定性不作为本轮已验证能力。

# 成绩表的统计与权限化查询

Python 期末课程设计（第 1 题）。

## 运行

```bash
python main.py --input <数据目录> --output result.json
```

数据目录需包含 `scores.csv` 与 `config.json`。程序只读取输入目录，不修改原始成绩表。

普通用户视图（只能看本人记录、本人排名与本人统计）：

```bash
python main.py --input data_web --output student.json --role student --sid 20230009
```

## 目录

```
main.py                 命令行入口（argparse，调用 web_scores.run）
web_scores/             核心实现包（六层：constants/errors/util/records/reader/stats/output/auth_checks/core）
self_check.py           课程提供的入口契约自检
data/data_web/          题 1 公共数据（scores.csv + config.json），可直接运行
tests/run_cases.py      17 条边界与异常用例的执行脚本
tests/用例表.md          用例表（含基线对比与抗硬编码结果）
tests/case_results.json 用例执行明细
docs/课程设计报告.docx    课程设计报告（五段 + 附录 A/B）
docs/figures/           报告插图 7 张（模块依赖图、数据流图、权限流程图、脏数据修复流程图、原子写入与探针图、用例通过率、各科及格情况）
docs/开发日志.md         开发过程中的真实报错与修复记录
evidence/               self_check 输出、运行输出、result.json 与导出结果留档
```

## 快速运行

```bash
python main.py --input data/data_web --output result.json
```

## 自测

```bash
python self_check.py --task web --input data/data_web --cmd "python main.py"
python tests/run_cases.py data/data_web
```

## 结果文件

`result.json` 包含：配置、统计（各科及格率 / 均分 / 覆盖率）、排名（含并列组）、
越权断言、CRUD 自检、问题行清单、修复决策、导出往返与幂等校验、写保护探针结果。

## 依赖

仅使用 Python 标准库（3.10+），无需安装第三方包。
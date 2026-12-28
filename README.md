# 本地后台任务运行器

**简体中文** · [English](README.en.md) · [项目详情](https://a279679426.github.io/background-job-runner.html)

## 长任务放到后台以后，怎么查日志和退出码？

把长时间运行的命令放到后台，保留任务编号、退出状态和日志。适合构建、格式转换和批处理。

```mermaid
flowchart LR
  A["启动命令"] --> B["任务编号"] --> C["状态与日志"] --> D["退出码"]
```

## 快速开始

在可使用 Python 3 的终端运行一个只打印 hello 的短任务。

```sh
python3 scripts/jobctl.py start --name hello --timeout-seconds 30 -- python3 -c 'print("hello")'
python3 scripts/jobctl.py list
```

把返回的任务编号代入  `python3 scripts/jobctl.py status JOB_ID` 查看退出码，再执行 `python3 scripts/jobctl.py tail JOB_ID` 读取输出。

## 使用说明

任务信息默认保存在 `~/.codex/background-jobs`。命令参数会写入记录，避免传入凭据。需要交互确认的操作留在前台。

## 相关文件

[scripts/jobctl.py](scripts/jobctl.py) · [SKILL.md](SKILL.md)

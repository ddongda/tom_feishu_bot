---
name: feishu-log-extract
description: >-
  当需要从超大飞书云盘 ZIP 日志包中按需提取指定 ANR trace、DropBox 或某时段 logcat 时使用
  （通过 HTTP Range 仅下载目标条目，避免整包下载超时或 EOF）。
---

# 飞书云盘大日志包精确提取（HTTP Range）

- **统一 CLI 入口**：`"{{PYTHON_BIN}}" "{{KIT_DIR}}/tools/feishu_extract.py"`（纯 Python 3.10+ 标准库，无需整包下载）

## 标准用法

```bash
# 1. 列出飞书目录中的日志文件
"{{PYTHON_BIN}}" "{{KIT_DIR}}/tools/feishu_extract.py" list --folder-token <FOLDER_TOKEN>

# 2. 获取大 ZIP 包的中央目录清单（极快，只读尾部目录）
"{{PYTHON_BIN}}" "{{KIT_DIR}}/tools/feishu_extract.py" manifest --file-token <FILE_TOKEN> --out ./manifest.json

# 3. 按正则仅提取目标 ANR / DropBox / 目标时段 logcat
"{{PYTHON_BIN}}" "{{KIT_DIR}}/tools/feishu_extract.py" extract \
  --file-token <FILE_TOKEN> \
  --manifest ./manifest.json \
  --match-regex '(dropbox/|tombstone|anr/|logcat/logd/<目标时段正则>)' \
  --out-dir ./extracted_logs
```

## 鉴权与安全说明

- 优先使用本机已登录的 `lark-cli` 用户凭据，或通过环境变量 `FEISHU_USER_ACCESS_TOKEN` / `~/.feishu-log-extract/config.json` 提供；**严禁打印、落盘明文 Token**。
- 每次提取必须指定新输出目录，避免覆盖已有证据；内置严格 HTTP 206、ZIP CRC32 与路径穿越校验。

#!/bin/zsh
set -e
cd "${0:A:h}"
if [[ ! -x .venv/bin/python ]]; then
    echo "请先按 README 安装 Python 3.12 和项目依赖。"
    exit 1
fi
echo "正在校验和载入完整课件。演示使用临时数据库，关闭窗口后重置。"
echo "如钥匙串中有循图的 DeepSeek 密钥，演示会启用云端 AI。导入课件仍需单独授权。"
exec .venv/bin/python main.py --presentation --use-saved-deepseek

@echo off
rem 本地跑数据：执行 Python 数据管线（骨架，待接入真实数据）
cd /d "%~dp0"

echo 运行数据更新脚本...
python scripts\update.py --all
if errorlevel 1 (
  echo 运行失败，请检查 Python 环境与依赖（pip install -r requirements.txt）
  exit /b 1
)
echo 数据更新完成。

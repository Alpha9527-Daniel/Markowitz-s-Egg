@echo off
rem 本地预览：编译 CSS + 启动 Hugo 开发服务器
cd /d "%~dp0"

echo [1/2] 编译 Tailwind CSS...
call npm run build:css
if errorlevel 1 (
  echo 编译失败，请先运行 npm install
  exit /b 1
)

echo [2/2] 启动 Hugo 预览服务器 http://localhost:1313
hugo server -D

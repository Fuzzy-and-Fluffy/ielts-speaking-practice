@echo off
chcp 65001 >nul
title IELTS Speaking Practice
echo 模考网页将在浏览器打开。使用期间请保留此窗口。
python "%~dp0serve_examiner.py" --open
if errorlevel 1 pause

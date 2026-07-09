# BatchImageReplace · 图片快速替换

支持批量快速替换图片。使用 Cursor 开发的 Windows 程序【图片快速替换】，支持单个与批量替换项目中的图片。

**用法：** 拖选项目中想要替换的图片，并对应拖入蓝湖导出的新图，点击「执行替换」即可快速完成替换。

**目的：** 减少日常替换蓝湖图片时的重命名、复制、粘贴、寻找目录等繁琐操作。

![单个模式](https://github.com/user-attachments/assets/37361dba-2e52-42f4-911d-cbc132116313)
![批量模式](https://github.com/user-attachments/assets/267fe918-b4dd-4dcb-bc04-154eb9010e46)

Windows 桌面工具：用「新图片」的内容覆盖「原图片」，新图文件保留在原路径。

## 功能

- **单个模式**：分别选择/拖入原图与新图，确认后一键替换
- **批量模式**：拖入多张原图与新图，自动配对，勾选后批量替换
- 支持常见图片格式：webp、png、jpg、jpeg、gif、bmp、tif、tiff、avif、ico 等
- 自绘界面，适配高 DPI 与跨屏缩放

## 运行方式

### 方式一：直接运行 exe（推荐）

执行 `build_exe.bat` 打包后，在 `dist/图片快速替换.exe` 双击运行，无需安装 Python。

### 方式二：源码运行

```bash
pip install -r requirements.txt
python rename_gui.py
```

## 打包

```bash
build_exe.bat
```

或：

```bash
python -m pip install pyinstaller windnd Pillow
python -m PyInstaller --onefile --windowed --name "图片快速替换" --icon "assets\app_icon.ico" --add-data "assets\app_icon.ico;assets" --add-data "assets\app_icon.png;assets" --hidden-import=PIL._tkinter_finder --collect-submodules PIL rename_gui.py
```

## 项目结构

| 文件 | 说明 |
|------|------|
| `rename_gui.py` | 图形界面（Tkinter） |
| `rename_core.py` | 替换逻辑 |
| `rename_from_image.py` | 命令行入口 |
| `build_exe.bat` | 一键打包脚本 |
| `assets/` | 应用图标 |

## 系统要求

- Windows 10 / 11（64 位）

## 用法简述

1. 将项目中待替换的图片拖入「原图片」区域
2. 将蓝湖/设计稿导出的新图拖入「新图片」区域
3. 点击「执行替换」

批量模式下可一次拖入多张图片，按顺序自动配对。

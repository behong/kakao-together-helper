"""Windowed entry point; --check also works for packaged setup checks."""
import sys


def main():
    if len(sys.argv) > 1:
        from app.cli import main as cli_main
        return cli_main()
    try:
        from app.ui import launch
        launch()
        return 0
    except Exception:
        from tkinter import messagebox
        messagebox.showerror('실행 오류', '도우미를 열 수 없습니다. install.cmd로 설치를 확인하거나 run-cli.cmd를 실행하세요.')
        return 1


if __name__ == '__main__':
    raise SystemExit(main())

# -*- coding: utf-8 -*-
"""学生自检脚本（基本项）：验证自己的 main.py 是否符合统一入口契约
用法：
  python self_check.py --task ocr --input data_ocr --cmd "python main.py"
它只检查三件事，**不校验业务逻辑对错、不代替教师验收，不等于得分**：
  1. 输入目录必需文件是否齐全
  2. --input / --output 命令入口能否正常执行
  3. result.json 是否是合法 JSON 文件
提高项（选做，不做不扣分）：复制一份目录，手动改 config.json / charset.txt / vocab.txt
  的值，再跑一次；结果不跟着变说明硬编码了，这组加分拿不到。
"""
import sys, os, json, argparse, subprocess, shlex
from pathlib import Path

REQUIRED = {
    "web":  ["scores.csv", "config.json"],
    "sim":  ["config.json", "theory_ber.csv", "README.txt"],
    "ocr":  ["images.npy", "labels.txt", "charset.txt"],
    "text": ["samples.csv", "vocab.txt"],
}

TIPS = {
    "web":  "把 config.json 的 pass_line 改掉，统计结果必须跟着变",
    "sim":  "改 snr_db 点数或 channel，曲线与 result.json 必须跟着变",
    "ocr":  "往 charset.txt 加 3 个字符，类别数必须跟着变（不许硬编码 12）",
    "text": "往 vocab.txt 加几个词，词表维度必须跟着变",
}

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--task", required=True, choices=list(REQUIRED))
    ap.add_argument("--input", required=True)
    ap.add_argument("--cmd", default="python main.py")
    a = ap.parse_args()

    d = Path(a.input)
    out = d / "self_check_result.json"

    # 1) 检查输入目录必需文件清单
    miss = [f for f in REQUIRED[a.task] if not (d / f).exists()]
    print(f"[1] 输入目录 {d}")
    for f in REQUIRED[a.task]:
        print(f"    {'OK ' if (d/f).exists() else 'MISS'} {f}")
    if miss:
        print(f"    缺失文件: {miss} —— 请索取完整数据包")
        return

    if out.exists():
        out.unlink()

    # 命令拆分：关闭 shell=True；类 Unix 支持引号内的空格路径，Windows 保留反斜杠
    cmd_parts = a.cmd.strip().split() if os.name == "nt" else shlex.split(a.cmd)
    full_cmd = cmd_parts + ["--input", str(d), "--output", str(out)]
    print(f"[2] 执行命令: {' '.join(full_cmd)}")

    try:
        r = subprocess.run(
            full_cmd,
            shell=False,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=120
        )
        if r.stdout.strip():
            print("    stdout:", r.stdout.strip()[:300])
        if r.returncode != 0:
            print(f"    程序异常退出，返回码 {r.returncode}")
            print("    stderr:", r.stderr.strip()[:500])
            return
    except subprocess.TimeoutExpired:
        print("    执行超时(120s)，代码可能存在死循环")
        return

    # 3) 校验输出结果文件
    if not out.exists():
        print("    self_check_result.json 未生成，请检查 --output 参数解析逻辑")
        return
    try:
        obj = json.loads(out.read_text(encoding="utf-8"))
    except Exception as e:
        print(f"    result.json JSON解析失败: {e}")
        return

    print("[3] result.json 解析为合法JSON")
    if isinstance(obj, dict):
        for k, v in obj.items():
            s = repr(v)
            print(f"    {k}: {s[:100]}{'...' if len(s) > 100 else ''}")

    print("\n=== 入口契约自检完成 ===")
    print("注意：仅代表命令可运行、输出合法JSON，**不代表功能正确、不等于拿到分数**。")
    print("基本项由助教在公共数据包上运行 + 看代码/报告判定；隐藏集只用于提高项加分（选做）。")
    print(f"拔高项自测建议：{TIPS[a.task]}")

if __name__ == "__main__":
    main()
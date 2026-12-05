#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
统一二进制上传脚本。

作用：把散落在各个工程的 Android/服务端二进制收集到本仓库 assets/，
      自动算 size + sha256 生成 manifest.json 和 version.txt，
      然后 commit + push 到 Hululu007/MyCatVodSpiders-Bin。

App 端（RuntimeBinaryProvider）从 ghproxy / GitHub API / raw 拉这里的文件，
校验 sha256 后落到用户可见的 /storage/emulated/0/BinLib/。

用法：
    python publish_all.py                 # 收集 + 生成清单 + commit + push
    python publish_all.py --no-push       # 只收集并刷新清单，不 push
    python publish_all.py --check         # 只校验现有文件与 manifest 是否一致

★ 新增二进制只改 SOURCES 列表，其余全自动。
"""

import argparse
import hashlib
import json
import os
import subprocess
import sys
from datetime import datetime

ROOT = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.join(ROOT, "assets")
MANIFEST = os.path.join(ROOT, "manifest.json")
VERSION = os.path.join(ROOT, "version.txt")

# ---------------------------------------------------------------------------
# 所有二进制来源：目标相对路径 -> 本机绝对路径
# 新增一个二进制，只在这里加一行。
# ---------------------------------------------------------------------------
SOURCES = {
    # --- 弹幕/设置代理（GoProxyAndroid 编译产物）---
    "arm64-v8a/libgoproxy.so": "D:/code/GoProxyAndroid/dist/arm64-v8a/libgoproxy.so",
    "armeabi-v7a/libgoproxy.so": "D:/code/GoProxyAndroid/dist/armeabi-v7a/libgoproxy.so",
    "goProxy-arm64": "D:/code/GoProxyAndroid/dist/goProxy-arm64",
    "goProxy-arm": "D:/code/GoProxyAndroid/dist/goProxy-arm",

    # --- 播放代理 libluserver.so（video_proxy_server_lib 私有 fork）---
    "arm64-v8a/libluserver.so": "D:/code/video_proxy_server_lib/dist/arm64-v8a/libluserver.so",
    "armeabi-v7a/libluserver.so": "D:/code/video_proxy_server_lib/dist/armeabi-v7a/libluserver.so",

    # --- MediaGate 网关 ---
    "mg-arm64": "D:/code/MediaGate/dist/jarpack/lib/mg-arm64",
    "mg-arm": "D:/code/MediaGate/dist/jarpack/lib/mg-arm",
    "mg-x64": "D:/code/MediaGate/dist/jarpack/lib/mg-x64",

    # --- 红果短剧 ---
    "hongguo-android-arm64": "D:/code/hongguo-go/dist/hongguo-android-arm64",
    "hongguo-android-armv7": "D:/code/hongguo-go/dist/hongguo-android-armv7",

    # --- ddddocr OCR ---
    "ocrdddd-android-arm64": "D:/code/MediaGate/work/_ocr_peek/ocrdddd-android-arm64",
    "ocrdddd-android-armv7": "D:/code/MediaGate/work/_ocr_peek/ocrdddd-android-armv7",
    "libonnxruntime.so.arm64-v8a": "D:/code/MediaGate/work/_ocr_peek/libonnxruntime.so.arm64-v8a",
    "libonnxruntime.so.armeabi-v7a": "D:/code/MediaGate/work/_ocr_peek/libonnxruntime.so.armeabi-v7a",

    # --- 局域网播放代理服务端 ---
    "server/video-proxy-server-linux-amd64": "D:/code/video_proxy_server_lib/dist/video-proxy-server-linux-amd64",
    "server/video-proxy-server-linux-arm64": "D:/code/video_proxy_server_lib/dist/video-proxy-server-linux-arm64",
}

# 这些路径在 assets/ 之外（server/），单独处理
SERVER_PREFIX = "server/"

SOURCES_META = {
    "arm64-v8a/libgoproxy.so": {"abi": "arm64-v8a", "kind": "goproxy-so"},
    "armeabi-v7a/libgoproxy.so": {"abi": "armeabi-v7a", "kind": "goproxy-so"},
    "goProxy-arm64": {"abi": "arm64-v8a", "kind": "goproxy-bin"},
    "goProxy-arm": {"abi": "armeabi-v7a", "kind": "goproxy-bin"},
    "arm64-v8a/libluserver.so": {"abi": "arm64-v8a", "kind": "luserver-so"},
    "armeabi-v7a/libluserver.so": {"abi": "armeabi-v7a", "kind": "luserver-so"},
    "mg-arm64": {"abi": "arm64-v8a", "kind": "mediagate"},
    "mg-arm": {"abi": "armeabi-v7a", "kind": "mediagate"},
    "mg-x64": {"abi": "x86_64", "kind": "mediagate"},
    "hongguo-android-arm64": {"abi": "arm64-v8a", "kind": "hongguo"},
    "hongguo-android-armv7": {"abi": "armeabi-v7a", "kind": "hongguo"},
    "ocrdddd-android-arm64": {"abi": "arm64-v8a", "kind": "ocrdddd"},
    "ocrdddd-android-armv7": {"abi": "armeabi-v7a", "kind": "ocrdddd"},
    "libonnxruntime.so.arm64-v8a": {"abi": "arm64-v8a", "kind": "onnxruntime"},
    "libonnxruntime.so.armeabi-v7a": {"abi": "armeabi-v7a", "kind": "onnxruntime"},
    "server/video-proxy-server-linux-amd64": {"abi": "linux-amd64", "kind": "server"},
    "server/video-proxy-server-linux-arm64": {"abi": "linux-arm64", "kind": "server"},
}

FALLBACKS = {
    "arm64-v8a/libluserver.so": "http://android.lushunming.qzz.io/json/server-android-arm64.so",
    "armeabi-v7a/libluserver.so": "http://android.lushunming.qzz.io/json/server-android-arm.so",
}


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def target_path(rel):
    # server/* 直接放仓库根下的 server/，其余放 assets/
    if rel.startswith(SERVER_PREFIX):
        return os.path.join(ROOT, rel.replace("/", os.sep))
    return os.path.join(ASSETS, rel.replace("/", os.sep))


def collect(verbose=True):
    """把 SOURCES 里的文件复制到本仓库对应位置。返回新增/变动的文件列表。"""
    changed = []
    missing = []
    for rel, src in SOURCES.items():
        if not os.path.isfile(src):
            missing.append((rel, src))
            continue
        dst = target_path(rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        src_hash = sha256_of(src)
        need = False
        if not os.path.isfile(dst):
            need = True
        elif sha256_of(dst) != src_hash:
            need = True
        if need:
            with open(src, "rb") as f_src, open(dst, "wb") as f_dst:
                f_dst.write(f_src.read())
            changed.append(rel)
            if verbose:
                print("  [更新] %s  <-  %s" % (rel, src))
        elif verbose:
            print("  [跳过] %s  (已一致)" % rel)
    if missing:
        print("\n[警告] 以下源文件不存在，本次跳过（不影响已有文件）：")
        for rel, src in missing:
            print("   %s  <-  %s" % (rel, src))
    return changed, missing


def build_manifest():
    """按当前仓库里的文件生成 manifest.json。

    ★ tag 的作用：jsDelivr 对分支引用（@main）是永久缓存，push 完拿到的是旧文件；
      但对 tag / commit 引用是实时回源且缓存正确。所以每次发布打一个 tag，
      App 用 manifest 里的 tag 去拼 jsDelivr 地址，既快又不会装到旧版本。
    """
    stamp = datetime.now().strftime("%Y%m%d%H%M%S")
    tag = "v" + stamp

    files = []
    for rel in sorted(SOURCES.keys()):
        path = target_path(rel)
        if not os.path.isfile(path):
            # 源不存在且仓库里也没有 → 不写进清单，避免 App 去下载一个不存在的文件
            continue
        entry = {
            "path": rel,
            "size": os.path.getsize(path),
            "sha256": sha256_of(path),
        }
        meta = SOURCES_META.get(rel, {})
        entry.update(meta)
        if rel in FALLBACKS:
            entry["fallback"] = FALLBACKS[rel]
        files.append(entry)

    manifest = {
        "//": "统一运行时二进制清单。所有二进制来自同一 GitHub 仓库，App 端按 sha256 校验后落到 /storage/emulated/0/BinLib/。",
        "version": 2,
        "tag": tag,
        "sources": [
            "https://gcore.jsdelivr.net/gh/Hululu007/MyCatVodSpiders-Bin@%s/" % tag,
            "https://gh-proxy.com/https://raw.githubusercontent.com/Hululu007/MyCatVodSpiders-Bin/main/",
            "https://api.github.com/repos/Hululu007/MyCatVodSpiders-Bin/contents/?ref=main (需 Accept: application/vnd.github.raw)",
        ],
        "files": files,
    }
    with open(MANIFEST, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
        f.write("\n")

    with open(VERSION, "w", encoding="utf-8") as f:
        f.write(stamp + "\n")
    print("\n[完成] manifest.json / version.txt 已生成，版本 %s，tag %s，共 %d 个文件"
          % (stamp, tag, len(files)))
    return stamp, tag


def check_manifest():
    """只校验仓库文件与 manifest 记录是否一致。"""
    if not os.path.isfile(MANIFEST):
        print("manifest.json 不存在")
        return False
    data = json.load(open(MANIFEST, encoding="utf-8"))
    ok = True
    for entry in data.get("files", []):
        rel = entry["path"]
        path = target_path(rel)
        if not os.path.isfile(path):
            print("  [缺失] %s" % rel)
            ok = False
            continue
        size = os.path.getsize(path)
        digest = sha256_of(path)
        if size != entry.get("size") or digest != entry.get("sha256"):
            print("  [不符] %s  size %d/%s  sha %s/%s"
                  % (rel, size, entry.get("size"), digest[:12], entry.get("sha256", "")[:12]))
            ok = False
    print("[校验] %s" % ("全部一致" if ok else "存在不一致"))
    return ok


def push(msg, tag=None):
    def run(args):
        print("  $ " + " ".join(args))
        subprocess.check_call(args, cwd=ROOT)

    proxy = os.environ.get("https_proxy") or os.environ.get("HTTPS_PROXY") or ""
    git = ["git"]
    if proxy:
        git += ["-c", "http.proxy=" + proxy, "-c", "https.proxy=" + proxy]
    run(git + ["add", "-A"])
    run(git + ["commit", "-m", msg])
    run(git + ["push"])
    if tag:
        # 打 tag 并推送：jsDelivr 用 tag 引用才能实时回源（@main 是永久缓存）
        run(git + ["tag", "-f", tag])
        run(git + ["push", "-f", "origin", tag])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-push", action="store_true", help="只收集并刷新清单，不 push")
    ap.add_argument("--check", action="store_true", help="只校验现有文件与 manifest")
    args = ap.parse_args()

    if args.check:
        sys.exit(0 if check_manifest() else 1)

    print("=== 收集二进制 ===")
    changed, missing = collect()
    print("\n=== 生成清单 ===")
    stamp, tag = build_manifest()

    if not args.no_push:
        print("\n=== 推送到 GitHub ===")
        push("publish binaries %s" % stamp, tag)
    else:
        print("\n[--no-push] 已跳过 push")


if __name__ == "__main__":
    main()

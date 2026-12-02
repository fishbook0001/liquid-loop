"""age 文件加密 wrapper (蒸馏自 Marvis 本机数据零加密的反面教训, LC_457 破甲落地)

Marvis 破甲洞察:
  - Marvis 本机 38K 会话 + 3.5K 长期记忆 + 14 个人脸聚类 + 537 文件索引
    全部明文 SQLite，无 SQLCipher，无文件级加密。

液环蒸馏:
  ① 用 age 做文件级加密 — NaCl + X25519 现代加密，比 SQLCipher 轻
  ② passphrase 存 macOS Keychain，不落盘
  ③ 写盘自动 .age 加密，读盘自动解密

依赖: age 二进制 (brew install age)；macOS security (Keychain API)
"""

from __future__ import annotations

import base64
import os
import secrets
import shutil
import subprocess
from pathlib import Path
from typing import Optional

KEYCHAIN_SERVICE = "liquid-loop"
KEYCHAIN_ACCOUNT = "age-passphrase"


class AgeCryptoError(Exception):
    pass


def _age_bin() -> str:
    p = shutil.which("age")
    if not p:
        raise AgeCryptoError(
            "age CLI 未安装 (brew install age 网络暂不可用)。\n"
            "  ① passphrase 已在 Keychain 就绪 (liquid crypto init 已完成)\n"
            "  ② 等网络通后: brew install age\n"
            "  ③ 恢复备份 plists 后才需要加密; 当前可在安装 age 前先继续其他工作")
    return p


def _keychain_store(key: str, value: str) -> None:
    subprocess.run(
        ["security", "add-generic-password",
         "-s", key, "-a", KEYCHAIN_SERVICE, "-w", value, "-U"],
        check=True, capture_output=True,
    )


def _keychain_read(key: str) -> Optional[str]:
    try:
        r = subprocess.run(
            ["security", "find-generic-password",
             "-s", key, "-a", KEYCHAIN_SERVICE, "-w"],
            check=True, capture_output=True, text=True,
        )
        return r.stdout.strip() or None
    except subprocess.CalledProcessError:
        return None


def _keychain_delete(key: str) -> None:
    try:
        subprocess.run(
            ["security", "delete-generic-password",
             "-s", key, "-a", KEYCHAIN_SERVICE],
            check=True, capture_output=True,
        )
    except subprocess.CalledProcessError:
        pass


def init_passphrase() -> str:
    if _keychain_read(KEYCHAIN_ACCOUNT):
        raise AgeCryptoError("passphrase 已存在。需要重置请先 crypto.reset_passphrase()")
    pw = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii")
    _keychain_store(KEYCHAIN_ACCOUNT, pw)
    return pw


def get_passphrase() -> Optional[str]:
    return _keychain_read(KEYCHAIN_ACCOUNT)


def reset_passphrase() -> str:
    _keychain_delete(KEYCHAIN_ACCOUNT)
    return init_passphrase()


def encrypt_data(plaintext: bytes) -> bytes:
    pw = get_passphrase()
    if not pw:
        raise AgeCryptoError("passphrase 未初始化")
    env = dict(os.environ)
    env["AGE_PASSPHRASE"] = pw
    r = subprocess.run(
        [_age_bin(), "--encrypt", "--passphrase"],
        input=plaintext, capture_output=True, env=env,
    )
    if r.returncode != 0:
        raise AgeCryptoError(f"加密失败: {r.stderr.decode()[:200]}")
    return r.stdout


def decrypt_data(ciphertext: bytes) -> bytes:
    pw = get_passphrase()
    if not pw:
        raise AgeCryptoError("passphrase 未初始化")
    env = dict(os.environ)
    env["AGE_PASSPHRASE"] = pw
    r = subprocess.run(
        [_age_bin(), "--decrypt", "--passphrase"],
        input=ciphertext, capture_output=True, env=env,
    )
    if r.returncode != 0:
        raise AgeCryptoError(f"解密失败: {r.stderr.decode()[:200]}")
    return r.stdout


def encrypt_file(src: Path, dst: Optional[Path] = None) -> Path:
    if dst is None:
        dst = src.with_suffix(src.suffix + ".age")
    data = src.read_bytes()
    dst.write_bytes(encrypt_data(data))
    return dst


def decrypt_file(src: Path, dst: Optional[Path] = None) -> Path:
    if dst is None:
        name = src.name
        if name.endswith(".age"):
            name = name[:-4]
        dst = src.parent / name
    data = src.read_bytes()
    dst.write_bytes(decrypt_data(data))
    return dst

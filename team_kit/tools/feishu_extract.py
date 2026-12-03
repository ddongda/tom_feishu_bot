#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Feishu Drive ZIP selective extraction, v1.1.0 (stdlib, Python 3.10+).

Use list -> probe -> manifest -> extract. See ../SKILL.md for credentials,
strict HTTP Range/ZIP integrity rules, evidence reports and limitations.
"""
import argparse
import hashlib
import ntpath
import os
import tempfile
import urllib.parse
import base64
import gzip
import json
import re
import struct
import sys
import time
import urllib.request
import urllib.error
import zlib
from pathlib import Path

# winreg/ctypes 仅在 Windows + lark-cli 凭据链路时才导入（延迟导入, 兼容非 Windows）

CONFIG_PATH = Path.home() / '.lark-cli' / 'config.json'
KEYCHAIN_REG_PATH = r'Software\LarkCli\keychain\lark-cli'
KEYCHAIN_SERVICE = 'lark-cli'
CRED_FILE = Path.home() / '.feishu-log-extract' / 'config.json'
API_BASE = 'https://open.feishu.cn'


def _dpapi_secret(account: str) -> str:
    """从 lark-cli keychain 注册表项解密凭据（DPAPI, 当前用户作用域, 仅 Windows）。"""
    import base64 as _b64
    import ctypes
    import winreg
    name = _b64.urlsafe_b64encode(account.encode()).decode().rstrip('=')
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, KEYCHAIN_REG_PATH) as k:
        encrypted = _b64.b64decode(winreg.QueryValueEx(k, name)[0])

    class Blob(ctypes.Structure):
        _fields_ = [('size', ctypes.c_ulong), ('data', ctypes.POINTER(ctypes.c_ubyte))]

    def blob(b):
        buf = ctypes.create_string_buffer(b)
        return Blob(len(b), ctypes.cast(buf, ctypes.POINTER(ctypes.c_ubyte))), buf

    inp, _ib = blob(encrypted)
    ent, _eb = blob((KEYCHAIN_SERVICE + '\0' + account).encode())
    out = Blob()
    if not ctypes.windll.crypt32.CryptUnprotectData(
            ctypes.byref(inp), None, ctypes.byref(ent), None, None, 1, ctypes.byref(out)):
        raise RuntimeError('DPAPI 解密失败（须以同一 Windows 用户运行）')
    try:
        return ctypes.string_at(out.data, out.size).decode()
    finally:
        ctypes.windll.kernel32.LocalFree(out.data)


def _token_from_larkcli() -> str:
    """读取 lark-cli 已登录的 user_access_token（沿用现有授权, 不发起新授权）。"""
    config = json.loads(CONFIG_PATH.read_text(encoding='utf-8-sig'))
    apps = config.get('apps', [])
    if isinstance(apps, dict):
        apps = list(apps.values())
    if not apps:
        raise RuntimeError('lark-cli 未配置任何应用, 请先 lark-cli auth login')
    app = apps[0]
    app_id = app['appId']
    users = app.get('users') or []
    if not users:
        raise RuntimeError('应用无已登录用户, 请先 lark-cli auth login')
    rec = json.loads(_dpapi_secret(app_id + ':' + users[0]['userOpenId']))
    if rec['expiresAt'] < time.time() * 1000:
        raise RuntimeError(
            'user token 已过期。先运行任意 lark-cli user 域命令触发自动刷新'
            '（如: lark-cli auth status），然后重试本脚本')
    return rec['accessToken']


def resolve_token(cli_token: str = None) -> str:
    """按优先级解析 token: --token > 环境变量 > 配置文件 > lark-cli keychain。"""
    if cli_token:
        return cli_token
    import os
    env = os.environ.get('FEISHU_USER_ACCESS_TOKEN')
    if env:
        return env
    if CRED_FILE.exists():
        try:
            cfg = json.loads(CRED_FILE.read_text(encoding='utf-8'))
            if cfg.get('user_access_token'):
                return cfg['user_access_token']
        except Exception:
            pass
    if CONFIG_PATH.exists() and sys.platform == 'win32':
        return _token_from_larkcli()
    raise RuntimeError(
        '未找到凭据。三选一:\n'
        '  1. --token <user_access_token>\n'
        '  2. 环境变量 FEISHU_USER_ACCESS_TOKEN\n'
        '  3. 安装并登录 lark-cli（Windows）后自动读取')


def files_download_url(file_token: str) -> str:
    return f'{API_BASE}/open-apis/drive/v1/files/{file_token}/download'


MAX_RANGE = 8 * 1024 * 1024
VERSION = '1.1.0'


class SameOriginRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        old, new = urllib.parse.urlsplit(req.full_url), urllib.parse.urlsplit(newurl)
        if (old.scheme, old.netloc) != (new.scheme, new.netloc):
            raise ValueError('拒绝跨源或降级重定向；未转发凭据')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _open(req, timeout):
    # Default HTTPSHandler retains certificate and hostname verification.
    return urllib.request.build_opener(SameOriginRedirect()).open(req, timeout=timeout)


def _range_response(url, token, start, end, timeout=60):
    if start < 0 or end < start:
        raise ValueError('无效 Range')
    req = urllib.request.Request(url, headers={
        'Authorization': 'Bearer ' + token,
        'Range': f'bytes={start}-{end}', 'Accept-Encoding': 'identity'})
    with _open(req, timeout=timeout) as r:
        if r.status != 206:
            raise ValueError(f'需要 HTTP 206，实际 HTTP {r.status}；拒绝读取整包')
        m = re.fullmatch(r'bytes (\d+)-(\d+)/(\d+)', r.headers.get('Content-Range', ''))
        if not m or (int(m[1]), int(m[2])) != (start, end) or int(m[3]) <= end:
            raise ValueError('Content-Range 与请求不一致')
        if r.headers.get('Content-Encoding', 'identity').lower() != 'identity':
            raise ValueError('Range 响应不应使用传输压缩')
        expected = end - start + 1
        data = r.read(expected + 1)
        if len(data) != expected:
            raise ValueError(f'Range 长度不符：{len(data)} != {expected}')
        return data, int(m[3])


def range_get(url: str, token: str, start: int, end: int, timeout: int = 60) -> bytes:
    if start < 0 or end < start:
        raise ValueError('无效 Range')
    chunks, total = [], None
    for pos in range(start, end + 1, MAX_RANGE):
        raw, current = _range_response(url, token, pos, min(end, pos + MAX_RANGE - 1), timeout)
        if total is not None and current != total:
            raise ValueError('下载期间归档总大小改变，请重新生成清单')
        total = current
        chunks.append(raw)
    return b''.join(chunks)


def total_size(url: str, token: str) -> int:
    return _range_response(url, token, 0, 0)[1]


def api_get_json(path: str, token: str, params: dict = None) -> dict:
    url = API_BASE + path
    if params:
        url += '?' + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={'Authorization': 'Bearer ' + token})
    with _open(req, timeout=60) as r:
        return json.loads(r.read().decode('utf-8'))


def cmd_list(args):
    token = resolve_token(args.token)
    files, seen, page_token = [], set(), None
    while True:
        params = {'folder_token': args.folder_token, 'page_size': 200}
        if page_token:
            params['page_token'] = page_token
        response = api_get_json('/open-apis/drive/v1/files', token, params)
        if response.get('code') != 0 or not isinstance(response.get('data'), dict):
            raise ValueError(f"飞书目录查询失败，业务码 {response.get('code')}；检查实际权限/身份")
        data = response['data']
        if not isinstance(data.get('files'), list):
            raise ValueError('目录响应缺少 data.files')
        files.extend(data['files'])
        if not data.get('has_more'):
            break
        page_token = data.get('next_page_token')
        if not page_token or page_token in seen:
            raise ValueError('目录分页不完整或分页标记重复')
        seen.add(page_token)
    from datetime import datetime
    for f in sorted(files, key=lambda x: int(x.get('modified_time', 0)), reverse=True):
        mt = datetime.fromtimestamp(int(f.get('modified_time', 0))).strftime('%m-%d %H:%M')
        print(f"{mt} | {f['type']:<7} | {f['name']} | {f['token']}")
    if not files:
        print('目录为空（已完成全部分页）')


def cmd_probe(args):
    token = resolve_token(args.token)
    url = files_download_url(args.file_token)
    total = total_size(url, token)
    raw = range_get(url, token, 0, min(1023, total - 1))
    print(json.dumps({'endpoint_ok': True, 'magic_zip': raw[:4] in
                     (b'PK\x03\x04', b'PK\x05\x06'), 'total_bytes': total,
                     'total_gb': round(total / 1024 ** 3, 2)}, ensure_ascii=False))


def parse_central_dir(cd: bytes) -> list:
    entries, i = [], 0
    while i < len(cd):
        if len(cd) - i < 46 or cd[i:i + 4] != b'PK\x01\x02':
            raise ValueError('中央目录损坏或截断')
        flags, method = struct.unpack_from('<HH', cd, i + 8)
        crc, csize, usize = struct.unpack_from('<III', cd, i + 16)
        nlen, elen, clen, disk = struct.unpack_from('<HHHH', cd, i + 28)
        offset = struct.unpack_from('<I', cd, i + 42)[0]
        end = i + 46 + nlen + elen + clen
        if end > len(cd):
            raise ValueError('中央目录字段长度超出边界')
        name = cd[i + 46:i + 46 + nlen].decode('utf-8' if flags & 0x800 else 'cp437')
        extra = cd[i + 46 + nlen:i + 46 + nlen + elen]
        values = [usize, csize, offset, disk]
        j = 0
        while j < len(extra):
            if j + 4 > len(extra):
                raise ValueError('ZIP extra 字段截断')
            hid, size = struct.unpack_from('<HH', extra, j)
            if j + 4 + size > len(extra):
                raise ValueError('ZIP extra 长度无效')
            if hid == 1:
                block, pos = extra[j + 4:j + 4 + size], 0
                # APPNOTE ZIP64 order: uncompressed, compressed, offset, disk.
                for k in range(4):
                    sentinel, width = (0xffff, 4) if k == 3 else (0xffffffff, 8)
                    if values[k] == sentinel:
                        if pos + width > len(block):
                            raise ValueError('ZIP64 扩展缺少必要字段')
                        values[k] = int.from_bytes(block[pos:pos + width], 'little')
                        pos += width
            j += 4 + size
        usize, csize, offset, disk = values
        if usize == 0xffffffff or csize == 0xffffffff or offset == 0xffffffff or disk != 0:
            raise ValueError('缺少 ZIP64 字段或不支持多卷 ZIP')
        if flags & 1:
            raise ValueError('不支持加密 ZIP')
        entries.append({'name': name, 'method': method, 'flags': flags, 'crc32': crc,
                        'csize': csize, 'usize': usize, 'offset': offset})
        i = end
    return entries


def write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')


def cmd_manifest(args):
    token = resolve_token(args.token)
    url = files_download_url(args.file_token)
    total = total_size(url, token)
    # 22-byte EOCD + maximum comment + preceding ZIP64 locator.
    tail_start = max(0, total - 65557 - 20)
    tail = range_get(url, token, tail_start, total - 1)
    idx = tail.rfind(b'PK\x05\x06')
    while idx >= 0:
        if idx + 22 <= len(tail) and idx + 22 + struct.unpack_from('<H', tail, idx + 20)[0] == len(tail):
            break
        idx = tail.rfind(b'PK\x05\x06', 0, idx)
    if idx < 0:
        raise ValueError('未找到有效 EOCD')
    disk, cd_disk, on_disk, count, cd_size, cd_offset = struct.unpack_from('<HHHHII', tail, idx + 4)
    if disk != 0 or cd_disk != 0 or on_disk != count:
        raise ValueError('不支持多卷 ZIP')
    loc_idx = idx - 20
    if loc_idx >= 0 and tail[loc_idx:loc_idx + 4] == b'PK\x06\x07':
        loc_disk, z64_offset, disks = struct.unpack_from('<IQI', tail, loc_idx + 4)
        if loc_disk != 0 or disks != 1:
            raise ValueError('不支持多卷 ZIP64')
        z64 = range_get(url, token, z64_offset, z64_offset + 55)
        if z64[:4] != b'PK\x06\x06' or struct.unpack_from('<Q', z64, 4)[0] < 44:
            raise ValueError('ZIP64 EOCD 无效')
        zdisk, zcd_disk = struct.unpack_from('<II', z64, 16)
        zcount, count, cd_size, cd_offset = struct.unpack_from('<QQQQ', z64, 24)
        if zdisk or zcd_disk or zcount != count:
            raise ValueError('不支持多卷 ZIP64')
    if cd_offset + cd_size > tail_start + idx:
        raise ValueError('中央目录越界')
    cd = range_get(url, token, cd_offset, cd_offset + cd_size - 1) if cd_size else b''
    entries = parse_central_dir(cd)
    if len(entries) != count:
        raise ValueError('中央目录条目数不完整')
    out = Path(args.out) if args.out else Path(f'manifest_{args.file_token[:8]}.json')
    # Keep the historical list layout. Each entry now carries CRC + archive binding.
    for e in entries:
        e['file_token'] = args.file_token
        e['archive_size'] = total
    write_json(out, entries)
    print(f'条目数: {len(entries)} | CD {len(cd)}B | 清单已存 {out}')


def read_entry(url: str, token: str, e: dict) -> bytes:
    if 'crc32' not in e or 'flags' not in e:
        raise ValueError('旧清单缺少 CRC/flags，请重新执行 manifest')
    if e['flags'] & 1:
        raise ValueError('不支持加密 ZIP')
    header = range_get(url, token, e['offset'], e['offset'] + 29)
    if header[:4] != b'PK\x03\x04':
        raise ValueError('本地文件头签名无效')
    flags, method = struct.unpack_from('<HH', header, 6)
    nlen, elen = struct.unpack_from('<HH', header, 26)
    if flags != e['flags'] or method != e['method']:
        raise ValueError('本地文件头与清单不一致')
    variable = range_get(url, token, e['offset'] + 30, e['offset'] + 29 + nlen + elen) if nlen + elen else b''
    if variable[:nlen].decode('utf-8' if flags & 0x800 else 'cp437') != e['name']:
        raise ValueError('本地文件名与清单不一致')
    start = e['offset'] + 30 + nlen + elen
    if 'archive_size' in e and start + e['csize'] > e['archive_size']:
        raise ValueError('条目数据越界')
    comp = range_get(url, token, start, start + e['csize'] - 1) if e['csize'] else b''
    if len(comp) != e['csize']:
        raise ValueError('条目压缩流长度不符')
    if method == 8:
        decoder = zlib.decompressobj(-15)
        raw = decoder.decompress(comp) + decoder.flush()
        if not decoder.eof or decoder.unused_data:
            raise ValueError('deflate 流截断或有额外数据')
    elif method == 0:
        raw = comp
    else:
        raise ValueError(f'不支持的 ZIP 压缩方法 {method}')
    if len(raw) != e['usize'] or zlib.crc32(raw) != e['crc32']:
        raise ValueError(f"{e['name']}: ZIP 大小或 CRC32 校验失败")
    return gzip.decompress(raw) if raw[:2] == b'\x1f\x8b' else raw


def safe_destination(root, name, flatten=False):
    name = name.replace('\\', '/')
    parts = name.split('/')
    reserved = {'CON', 'PRN', 'AUX', 'NUL'} | {f'{x}{n}' for x in ('COM', 'LPT') for n in range(1, 10)}
    if (not name or ntpath.splitdrive(name)[0] or name.startswith('/') or
        any(p in ('', '.', '..') or ':' in p or p.endswith((' ', '.')) or
            p.split('.')[0].upper() in reserved or any(ord(c) < 32 for c in p) for p in parts)):
        raise ValueError(f'不安全归档路径: {name!r}')
    root = Path(root).resolve()
    dest = (root / ('_'.join(parts) if flatten else name)).resolve()
    if not dest.is_relative_to(root) or dest == root:
        raise ValueError('归档路径越出输出目录')
    return dest


def cmd_extract(args):
    token = resolve_token(args.token)
    url = files_download_url(args.file_token)
    entries = json.loads(Path(args.manifest).read_text(encoding='utf-8-sig'))
    if args.match:
        sel = [e for e in entries if args.match in e['name']]
    elif args.match_regex:
        rx = re.compile(args.match_regex)
        sel = [e for e in entries if rx.search(e['name'])]
    else:
        raise ValueError('需提供 --match 或 --match-regex')
    sel = [e for e in sel if not e['name'].replace('\\', '/').endswith('/')]
    if not sel:
        raise ValueError('无匹配条目')
    out_dir = Path(args.out_dir)
    targets, seen = [], set()
    # Validate all selected paths and collisions before downloading any payload.
    for e in sel:
        safe_destination(out_dir, e['name'], False)
        dest = safe_destination(out_dir, e['name'].removesuffix('.gz'), args.flatten)
        key = str(dest).casefold()
        if key in seen or dest.exists():
            raise ValueError(f'输出路径冲突或已存在: {dest}')
        if e.get('file_token', args.file_token) != args.file_token:
            raise ValueError('清单与 file-token 不匹配，请重新生成')
        if 'crc32' not in e or 'flags' not in e:
            raise ValueError('旧清单缺少 CRC/flags，请重新执行 manifest')
        seen.add(key)
        targets.append(dest)
    print(f"匹配 {len(sel)} 条, 压缩共 {sum(e['csize'] for e in sel)/1024/1024:.1f} MB")
    out_dir.mkdir(parents=True, exist_ok=True)
    report = {'version': VERSION, 'status': 'running', 'entries': []}
    report_path = safe_destination(out_dir, 'extraction-report.json')
    if report_path.exists() or str(report_path.resolve()).casefold() in seen:
        raise ValueError('校验报告路径已存在或与条目冲突，请使用新输出目录')
    write_json(report_path, report)
    try:
        for e, dest in zip(sel, targets):
            raw = read_entry(url, token, e)
            # Recheck symlink resolution immediately before writing.
            dest = safe_destination(out_dir, e['name'].removesuffix('.gz'), args.flatten)
            dest.parent.mkdir(parents=True, exist_ok=True)
            with dest.open('xb') as f:
                f.write(raw)
            report['entries'].append({'name': e['name'], 'path': str(dest),
                                      'zip_crc32': e['crc32'], 'verified': True,
                                      'bytes': len(raw), 'sha256': hashlib.sha256(raw).hexdigest()})
            write_json(report_path, report)
            print(f"[OK] {e['name']} ({len(raw)/1024:.0f} KB), ZIP CRC核验通过，SHA256已记录")
    except Exception:
        report['status'] = 'failed'
        write_json(report_path, report)
        raise
    report['status'] = 'complete'
    write_json(report_path, report)
    print(f'完成 → {out_dir}；证据清单 {report_path}')


def main():
    p = argparse.ArgumentParser(
        description='飞书云盘 ZIP 日志包精准提取（不下整包, Range 秒级提取单文件）',
        epilog='凭据: --token / 环境变量 FEISHU_USER_ACCESS_TOKEN / '
               '~/.feishu-log-extract/config.json / lark-cli 登录（自动）')
    p.add_argument('--token', help='显式传入 user_access_token（优先级最高）')
    sub = p.add_subparsers(dest='cmd', required=True)

    sp = sub.add_parser('list', help='列 folder 内容')
    sp.add_argument('--folder-token', required=True)
    sp.set_defaults(fn=cmd_list)

    sp = sub.add_parser('probe', help='探测 files 接口与总大小')
    sp.add_argument('--file-token', required=True)
    sp.set_defaults(fn=cmd_probe)

    sp = sub.add_parser('manifest', help='拉中央目录生成清单')
    sp.add_argument('--file-token', required=True)
    sp.add_argument('--out', default=None)
    sp.set_defaults(fn=cmd_manifest)

    sp = sub.add_parser('extract', help='按清单提取条目')
    sp.add_argument('--file-token', required=True)
    sp.add_argument('--manifest', required=True)
    g = sp.add_mutually_exclusive_group(required=True)
    g.add_argument('--match', help='按名称子串过滤')
    g.add_argument('--match-regex', help='按正则过滤')
    sp.add_argument('--out-dir', default='./extracted')
    sp.add_argument('--flatten', action='store_true', help='目录名平铺（/ 换 _）')
    sp.set_defaults(fn=cmd_extract)

    args = p.parse_args()
    args.fn(args)


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
        sys.stderr.reconfigure(encoding='utf-8')
    main()



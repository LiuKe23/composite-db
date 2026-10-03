"""Standard-library-only release verification. Never extracts or executes archive content."""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import stat
import sys
import zipfile

MAX_TOTAL = 2 * 1024**3
MAX_FILES = 10000


class VerificationError(ValueError):
    pass


def sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def safe_name(name):
    return (isinstance(name, str) and bool(name) and '\\' not in name and ':' not in name
            and not name.startswith('/') and all(p not in ('', '.', '..') for p in name.split('/'))
            and all(ord(c) >= 32 for c in name))


def verify(archive, expected_sha256=None):
    archive = Path(archive)
    digest = sha256_file(archive)
    if expected_sha256 is not None:
        if not re.fullmatch('[a-fA-F0-9]{64}', expected_sha256):
            raise VerificationError('整包 SHA256 格式无效。')
        if digest != expected_sha256.lower():
            raise VerificationError('整包摘要不一致，文件可能损坏或与交付版本不符。')
    with zipfile.ZipFile(archive) as z:
        entries = z.infolist()
        names = [i.filename for i in entries]
        if len(entries) > MAX_FILES or sum(i.file_size for i in entries) > MAX_TOTAL:
            raise VerificationError('文件数量或解压总量超过校验上限。')
        if any(not safe_name(n) for n in names) or len(set(n.casefold() for n in names)) != len(names):
            raise VerificationError('归档含非法路径或重复文件名。')
        if any(stat.S_ISLNK(i.external_attr >> 16) or i.flag_bits & 1 for i in entries):
            raise VerificationError('归档不允许符号链接或加密文件。')
        if 'manifest.json' not in names or z.getinfo('manifest.json').file_size > 4 * 1024**2:
            raise VerificationError('缺少有效版本清单。')
        try:
            manifest = json.loads(z.read('manifest.json'))
            files = manifest['files']
            if not isinstance(files, dict) or not files or set(files) != set(names) - {'manifest.json'}:
                raise ValueError()
            if not isinstance(manifest['version'], str) or not re.fullmatch('[a-f0-9]{40}', manifest['code_commit']):
                raise ValueError()
            for name, entry in files.items():
                if not isinstance(entry, dict) or type(entry['bytes']) is not int or entry['bytes'] < 0:
                    raise ValueError()
                if not re.fullmatch('[a-f0-9]{64}', entry['sha256']):
                    raise ValueError()
        except (KeyError, ValueError, TypeError):
            raise VerificationError('版本清单格式错误或与归档文件列表不一致。') from None
        for name, entry in files.items():
            if z.getinfo(name).file_size != entry['bytes']:
                raise VerificationError('文件大小与清单不一致。')
            actual = hashlib.sha256()
            with z.open(name) as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b''):
                    actual.update(block)
            if actual.hexdigest() != entry['sha256']:
                raise VerificationError('包内文件摘要不一致。')
    return {'version': manifest['version'], 'code_commit': manifest['code_commit'],
            'files_verified': len(files), 'archive_sha256': digest,
            'external_checksum_checked': expected_sha256 is not None}


def main():
    parser = argparse.ArgumentParser(description='交付ZIP校验，不解压、不执行包内文件。')
    parser.add_argument('archive', type=Path)
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--sha256')
    group.add_argument('--checksum-file', type=Path)
    args = parser.parse_args()
    try:
        expected = args.sha256
        if args.checksum_file:
            words = args.checksum_file.read_text('utf-8-sig').strip().split(maxsplit=1)
            if not words: raise VerificationError('摘要文件为空。')
            expected = words[0]
        result = verify(args.archive, expected)
        print(f'校验通过：版本 {result["version"]}，{result["files_verified"]} 个文件完整。')
        print('代码提交：' + result['code_commit'])
        if not expected:
            print('未提供独立整包摘要，仅确认包内自洽；请用交付方提供的 .sha256 再核对。')
        print('SHA256 用于完整性核对，不是数字签名；归档和摘要均须来自可信交付方。')
        return 0
    except (VerificationError, OSError, zipfile.BadZipFile, RuntimeError):
        print('校验未通过：文件损坏、摘要不一致、格式错误或文件不可读。请重新取得交付包，不执行包内程序。', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())

"""从本地仓库一行安装 Skill；默认不覆盖已有目录，无网络和凭据操作。"""
import argparse
from pathlib import Path
import shutil


def install(target: Path) -> Path:
    source = Path(__file__).resolve().parent / 'zhuzhuxia-api'
    destination = target.expanduser().resolve() / source.name
    if destination.exists():
        raise FileExistsError(f'目标已存在，未覆盖：{destination}')
    if not (source / 'SKILL.md').is_file():
        raise FileNotFoundError('源 Skill 不完整，请先拉取完整仓库')
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(source, destination)
    return destination


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--agent', choices=['agents', 'claude', 'codex'], default='agents')
    parser.add_argument('--target', type=Path, help='自定义 Skill 父目录，优先于 --agent')
    args = parser.parse_args()
    defaults = {'agents': '~/.agents/skills', 'claude': '~/.claude/skills', 'codex': '~/.codex/skills'}
    try:
        print(f'已安装：{install(args.target or Path(defaults[args.agent]))}')
    except (OSError, shutil.Error) as exc:
        parser.exit(1, f'安装失败：{exc}\n')


if __name__ == '__main__':
    main()

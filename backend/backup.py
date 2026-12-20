import argparse
import shutil
import sqlite3
from datetime import datetime, timezone
from pathlib import Path


def backup(data_dir, target):
    data_dir, target = Path(data_dir).resolve(), Path(target).resolve()
    if target == data_dir or data_dir in target.parents:
        raise ValueError("备份目录必须位于数据目录之外")
    destination = target / datetime.now(timezone.utc).strftime("workbench-%Y%m%d-%H%M%S-%f")
    destination.mkdir(parents=True)
    with sqlite3.connect(data_dir / "workbench.sqlite3") as source, sqlite3.connect(destination / "workbench.sqlite3") as copy:
        source.backup(copy)
    if (data_dir / "files").is_dir():
        shutil.copytree(data_dir / "files", destination / "files")
    return destination


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="备份外贸单证工作台数据")
    parser.add_argument("data_dir")
    parser.add_argument("target")
    args = parser.parse_args()
    print(backup(args.data_dir, args.target))

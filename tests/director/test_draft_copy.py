"""Exercise the actual TS text backup codec at a fresh-process boundary."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest


def node(script, data):
    if not shutil.which("node"):
        pytest.skip("需要 Node 执行客户端草稿恢复")
    run = subprocess.run(
        [
            "node",
            "--experimental-strip-types",
            "--input-type=module",
            "-e",
            """import {packDraft, unpackDraft} from './DraftCopy.ts';
         import {readFileSync} from 'node:fs';
         const input = JSON.parse(readFileSync(0, 'utf8'));
         """
            + script,
        ],
        cwd=Path(__file__).parents[2] / "client",
        input=json.dumps(data, ensure_ascii=False).encode(),
        capture_output=True,
        check=True,
        timeout=15,
    )
    return json.loads(run.stdout)


def test_two_text_areas_survive_reopen_and_conflicts(tmp_path):
    payload = {
        "brief": {
            "task": "切换场景后返回",
            "source": '同一秒含固率 40%\n{"v":2,"pid":"p"}',
            "delivery": "both",
            "audience": "maintenance",
            "codex": "不改几何",
            "claude": "保留 0.001 t/h",
        },
        "scene": {
            "task": "S02",
            "prompt": "主表面",
            "camera": "前视",
            "constraints": "单位和标签一并保留",
            "box": "1,2,3,4",
            "width": 1280,
            "height": 720,
        },
    }
    saved = node('console.log(JSON.stringify(packDraft("p", 2, input)))', payload)
    file = tmp_path / "backup.json"
    file.write_text(saved, encoding="utf8")
    valid = file.read_text(encoding="utf8")
    variants = [
        valid.replace('"pid": "p"', '"pid": "q"'),
        valid.replace('"v": 2', '"v": 1'),
        valid.replace('"pid": "p"', '"pid": "q", "pid": "p"'),
        valid.replace('"v": 2', '"v": 2.00000000000000001'),
        valid.replace('"source":', '"source":"overwrite","source":'),
        valid.replace('"prompt":', '"pro\\u006dpt":"rear","prompt":'),
        valid.replace('"camera":', '"approved":true,"camera":'),
    ]
    assert len({valid, *variants}) == len(variants) + 1
    states = node(
        """let current;
        console.log(JSON.stringify(input.map(text => {
          try {
            current = unpackDraft("p", 2, text);
            return {loaded: true, current};
          } catch {
            return {loaded: false, current};
          }
        })));""",
        [valid, *variants, valid],
    )
    assert [s["loaded"] for s in states] == [True, *([False] * len(variants)), True]
    assert all(s["current"] == payload for s in states)
    assert file.read_text(encoding="utf8") == saved
